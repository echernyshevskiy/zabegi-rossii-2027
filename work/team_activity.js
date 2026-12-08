// Общие отметки. Секрет ключа остаётся внутри переходника, запросы не ставятся в офлайн-очередь.
const TeamRead=(()=>{
  const keyName='russia-races-2027-team-key-v1',introName='russia-races-2027-team-privacy-v1';
  const publicCacheName='russia-races-2027-team-public-v1',privateCacheName='russia-races-2027-team-private-v1';
  const maxCacheAge=24*60*60*1000;
  const validKey=value=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
  const positive=value=>Number.isSafeInteger(value)&&value>0;
  function takeLink(location,history) {
    const parts=location.hash.replace(/^#/,'').split(/[&?]/).filter(Boolean);
    const tokens=parts.filter(p=>p.startsWith('key='));
    if (!tokens.length) return {found:false};
    const rest=parts.filter(p=>!p.startsWith('key='));
    history.replaceState(history.state,'',location.pathname+location.search+(rest.length?'#'+rest.join('&'):''));
    let key;
    try {key=decodeURIComponent(tokens[0].slice(4));} catch {}
    return {found:true,key:tokens.length===1&&validKey(key)?key:null};
  }
  function normalize(data,privateRead) {
    if (!data||data.protocol!=='team-marks-v1'||data.ok!==true||!data.races||typeof data.races!=='object'||Array.isArray(data.races)) throw Error('response');
    function group(value) {
      if (!value||!Number.isSafeInteger(value.count)||value.count<0||value.count>10000) throw Error('group');
      const result={count:value.count};
      if (privateRead) {
        if (!Array.isArray(value.members)||value.members.length!==value.count) throw Error('members');
        const ids=new Set();
        result.members=value.members.map(member=>{
          if (!member||!positive(member.id)||typeof member.nick!=='string'||member.nick.length>200||ids.has(member.id)) throw Error('member');
          ids.add(member.id);return {id:member.id,nick:member.nick};
        });
      } else if (Object.hasOwn(value,'members')) throw Error('public_names');
      return result;
    }
    const races=Object.create(null);
    for (const [id,race] of Object.entries(data.races)) {
      if (!/^[1-9]\d*$/.test(id)||!positive(Number(id))||!race||!race.distances||typeof race.distances!=='object'||Array.isArray(race.distances)) throw Error('race');
      const item={want:group(race.want),run:group(race.run),distances:Object.create(null)};
      for (const [id,buyers] of Object.entries(race.distances)) {
        if (!/^[1-9]\d*$/.test(id)||!positive(Number(id))) throw Error('distance');
        item.distances[id]=group(buyers);
      }
      if (privateRead) {
        const buyers=new Set(item.run.members.map(p=>p.id));
        if (item.want.members.some(p=>buyers.has(p.id))) throw Error('duplicate_buyer');
      }
      races[id]=item;
    }
    let me=null;
    if (privateRead) {
      if (!data.me||!positive(data.me.id)||typeof data.me.nick!=='string'||data.me.nick.length>200) throw Error('identity');
      me={id:data.me.id,nick:data.me.nick};
    } else if (data.me||data.own) throw Error('public_identity');
    const own=[];
    if (privateRead&&data.own!==undefined) {
      if (!Array.isArray(data.own)) throw Error('own');
      const seen=new Set();
      for (const mark of data.own) {
        if (!mark||!positive(mark.raceId)||!['хочу','купил'].includes(mark.kind)||
          (mark.kind==='купил'?!positive(mark.distanceId):mark.distanceId!==null)) throw Error('own_mark');
        const token=mark.raceId+':'+mark.kind+':'+mark.distanceId;
        if (seen.has(token)) throw Error('own_duplicate');
        seen.add(token);own.push({raceId:mark.raceId,kind:mark.kind,distanceId:mark.distanceId});
      }
    }
    const points=data.supportPoints??[];
    if (!Array.isArray(points)||points.length>2000) throw Error('support_points');
    const supportPoints=points.map(point=>{
      if (!point||!positive(point.raceId)||(point.distanceId!==null&&!positive(point.distanceId))) throw Error('support_point');
      const result={raceId:point.raceId,distanceId:point.distanceId};
      const fields=['place','hours','supplies','contact'];
      if (fields.some(field=>Object.hasOwn(point,field))) {
        for (const field of fields) {
          if (typeof point[field]!=='string'||point[field].length>50000) throw Error('support_detail');
          result[field]=point[field];
        }
      }
      return result;
    });
    return {races,me,own,supportPoints,writable:privateRead&&Array.isArray(data.own)};
  }
  function create(options) {
    const {endpoint,storage,location,history,fetch:fetcher,onChange=()=>{},now=Date.now,
      setTimer=setTimeout,clearTimer=clearTimeout,Controller=AbortController,uuid=()=>crypto.randomUUID(),diagnostics=null}=options;
    let key=null,intro=false,persistent=true,phase='idle',snapshot=null,accessError='',generation=0,pending=null,controller=null;
    let own=[],memberId=null,writing=false,cached=false;
    let proposal={status:'idle',message:'',retryable:false},proposalOperation=null;
    const operations=new Map();
    const token=mark=>mark.raceId+':'+mark.kind+':'+(mark.distanceId??null);
    function save(name,value) {try {if (value===null) storage.removeItem(name);else storage.setItem(name,value);return true;} catch {persistent=false;return false;}}
    function stored(name) {try {return storage.getItem(name);} catch {persistent=false;return null;}}
    function loadCache(name,owner) {
      try {
        const entry=JSON.parse(stored(name));
        if (!entry) return null;
        if (entry.endpoint!==endpoint||entry.key!==owner||!Number.isFinite(entry.at)||
            now()<entry.at||now()-entry.at>=maxCacheAge) throw Error('expired');
        return normalize(entry.data,Boolean(owner));
      } catch {save(name,null);return null;}
    }
    function storeCache(next) {
      const data={protocol:'team-marks-v1',ok:true,races:next.races,supportPoints:next.supportPoints};
      if (key&&next.me) save(privateCacheName,JSON.stringify({endpoint,key,at:now(),
        data:{...data,me:next.me,own:next.own}}));
      const races=Object.fromEntries(Object.entries(next.races).map(([id,race])=>[id,{
        want:{count:race.want.count},run:{count:race.run.count},
        distances:Object.fromEntries(Object.entries(race.distances).map(([id,group])=>[id,{count:group.count}]))
      }]));
      const supportPoints=next.supportPoints.map(({raceId,distanceId})=>({raceId,distanceId}));
      save(publicCacheName,JSON.stringify({endpoint,key:null,at:now(),data:{...data,races,supportPoints}}));
    }
    if (endpoint) {
      let link;
      try {link=takeLink(location,history);} catch {link={found:true,key:null};accessError='Не удалось обработать личную ссылку. Откройте её заново в обычном браузере.';}
      if (link.found) {
        key=link.key;
        save(keyName,key);save(introName,null);
        if (!key) accessError='Личная ссылка некорректна. Попросите новую у владельца.';
      } else {
        const saved=stored(keyName);
        key=validKey(saved)?saved:null;
        if (saved&&!key) save(keyName,null);
      }
      intro=Boolean(key)&&stored(introName)!=='yes';
      const privateSnapshot=key?loadCache(privateCacheName,key):null;
      if (!key) save(privateCacheName,null);
      snapshot=privateSnapshot||loadCache(publicCacheName,null);
      if (snapshot) {snapshot.writable=false;own=snapshot.own;cached=true;}
    }
    function state() {return {enabled:Boolean(endpoint),phase,me:snapshot?.me||null,snapshot,own,memberId,writing,proposal,
      operations:[...operations.values()].map(({mark,status,message})=>({mark,status,message})),
      hasKey:Boolean(key),intro,persistent,accessError,cached};}
    function accept(data,privateRead) {
      const next=normalize(data,privateRead);
      if (privateRead&&memberId!==null&&next.me.id!==memberId) throw Error('identity_changed');
      snapshot=next;own=next.own;memberId=next.me?.id??null;phase='ready';cached=false;
      storeCache(next);
    }
    function revoke(error) {
      key=null;snapshot=null;own=[];memberId=null;intro=false;cached=false;operations.clear();
      proposal={status:'idle',message:'',retryable:false};proposalOperation=null;
      save(keyName,null);save(introName,null);save(privateCacheName,null);
      accessError=error==='inactive'?'Ваш доступ отключён. Обратитесь к владельцу.':'Личная ссылка недействительна. Попросите новую у владельца.';
      phase='unavailable';
    }
    function notify() {onChange(state());}
    async function refresh({source='background'}={}) {
      if (!endpoint) return;
      if (writing) return;
      if (pending) return pending;
      const id=++generation,readKey=key;
      const measurement=readKey&&source==='navigation'?diagnostics?.begin({action:1,navigation:true}):null;
      let diagnosticResult=0,diagnosticTiming;
      phase='loading';notify();
      const activeController=new Controller();controller=activeController;
      const timer=setTimer(()=>activeController.abort(),20000);
      let publicFallback=false;
      pending=(async()=>{
        try {
          const url=new URL(endpoint);
          url.searchParams.set('read',String(now()));
          if (readKey) url.searchParams.set('key',readKey);
          const response=await fetcher(url.href,{method:'GET',mode:'cors',credentials:'omit',redirect:'follow',cache:'no-store',signal:activeController.signal});
          if (!response.ok) throw Error('http');
          const data=await response.json();
          if (id!==generation) return;
          if (data?.ok===false&&['invalid_key','inactive'].includes(data.error)&&readKey) {
            revoke(data.error);publicFallback=true;
          } else {
            accept(data,Boolean(readKey));
            diagnosticResult=1;diagnosticTiming=data.timing;
          }
        } catch {
          if (id!==generation) return;
          snapshot=null;own=[];cached=false;phase='unavailable';save(privateCacheName,null);
        } finally {
          clearTimer(timer);
          if (id===generation) {
            pending=null;controller=null;notify();
            if (measurement) diagnostics.finish(measurement,{result:diagnosticResult,timing:diagnosticTiming});
            if (publicFallback) return refresh();
          } else if (measurement) diagnostics.finish(measurement,{result:2});
        }
      })();
      return pending;
    }
    function logout({keepStoredKey=false}={}) {
      ++generation;controller?.abort();pending=null;controller=null;
      key=null;snapshot=null;own=[];memberId=null;writing=false;operations.clear();intro=false;accessError='';cached=false;
      proposal={status:'idle',message:'',retryable:false};proposalOperation=null;
      if (!keepStoredKey&&!save(keyName,null)) accessError='Не удалось удалить сохранённый ключ из браузера. Не используйте личную ссылку на общем устройстве до удаления ключа.';
      save(introName,null);
      if (!save(privateCacheName,null)) accessError+=' Не удалось удалить локальную копию данных участника. Очистите данные сайта в браузере.';
      phase='idle';notify();return refresh();
    }
    async function write(mark,{retry=false}={}) {
      if (!endpoint||!key||memberId===null||writing) return false;
      if (!positive(mark.raceId)||!['хочу','купил'].includes(mark.kind)||!['поставить','снять'].includes(mark.state)||
        (mark.kind==='купил'?!positive(mark.distanceId):mark.distanceId!=null)) return false;
      const name=token(mark),previous=operations.get(name);
      // После неопределённого ответа повторяем прежнее тело и UUID, не переворачиваем состояние.
      let operation=previous;
      if (previous?.status==='error'&&!retry) return false;
      if (!retry) {
        if (!snapshot?.writable||phase!=='ready') return false;
        const clean={raceId:mark.raceId,kind:mark.kind,distanceId:mark.distanceId??null,state:mark.state};
        operation={mark:clean,body:JSON.stringify({protocol:'team-marks-v1',key,requestId:uuid(),...clean}),status:'saving',message:''};
        operations.set(name,operation);
      } else if (!operation||operation.status!=='error') return false;
      const measurement=diagnostics?.begin({action:operation.mark.state==='поставить'?2:3,kind:operation.mark.kind==='хочу'?1:2});
      let diagnosticTiming;
      const id=++generation;
      controller?.abort();pending=null;
      writing=true;operation.status='saving';operation.message='Сохраняется…';notify();
      const activeController=new Controller();controller=activeController;
      const timer=setTimer(()=>activeController.abort(),20000);
      let fallback=false,success=false;
      try {
        const response=await fetcher(endpoint,{method:'POST',mode:'cors',credentials:'omit',redirect:'follow',cache:'no-store',
          headers:{'Content-Type':'text/plain;charset=UTF-8'},body:operation.body,signal:activeController.signal});
        if (!response.ok) throw Error('http');
        const data=await response.json();
        if (id!==generation) return false;
        if (data?.ok===false&&['invalid_key','inactive'].includes(data.error)) {revoke(data.error);fallback=true;}
        else {
          const receipt=data?.receipt,request=JSON.parse(operation.body);
          if (!data?.ok) {
            operation.message=data?.error==='rate_limit'?'Не удалось сохранить. Подождите минуту и повторите.':
              ['invalid_race','invalid_distance'].includes(data?.error)?'Не удалось сохранить. Обновите страницу и проверьте дистанцию.':'Не удалось сохранить. Повторите запрос.';
            throw Error('rejected');
          }
          if (!receipt||['requestId','raceId','kind','distanceId','state'].some(field=>receipt[field]!==request[field])) throw Error('receipt');
          accept(data,true);operations.delete(name);success=true;diagnosticTiming=data.timing;
        }
      } catch {
        if (id!==generation) return false;
        operation.status='error';
        if (!operation.message||operation.message==='Сохраняется…') operation.message='Не удалось сохранить. Ответ не получен; повторите тот же запрос.';
      } finally {
        clearTimer(timer);
        if (id===generation) {
          writing=false;controller=null;notify();
          if (measurement) diagnostics.finish(measurement,{result:success?1:0,timing:diagnosticTiming});
          if (fallback) await refresh();
        } else if (measurement) diagnostics.finish(measurement,{result:2});
      }
      return success;
    }
    function acknowledge() {intro=false;save(introName,'yes');notify();}
    async function submitProposal(data,{retry=false}={}) {
      if (!endpoint||!key||memberId===null||writing) return false;
      if (retry) {if (!proposalOperation||!proposal.retryable) return false;}
      else {
        if (phase!=='ready'||proposal.retryable) return false;
        const clean={};
        for (const field of ['name','place','date','source','type','details']) clean[field]=data?.[field];
        proposalOperation={requestId:uuid(),body:null};
        proposalOperation.body=JSON.stringify({protocol:'team-marks-v1',action:'proposal',key,requestId:proposalOperation.requestId,data:clean});
      }
      const operation=proposalOperation,id=++generation;
      controller?.abort();pending=null;writing=true;
      if (phase==='loading') phase=snapshot?'ready':'unavailable';
      proposal={status:'saving',message:'Заявка отправляется…',retryable:false};notify();
      const activeController=new Controller();controller=activeController;
      const timer=setTimer(()=>activeController.abort(),20000);
      let success=false,fallback=false;
      try {
        const response=await fetcher(endpoint,{method:'POST',mode:'cors',credentials:'omit',redirect:'follow',cache:'no-store',
          headers:{'Content-Type':'text/plain;charset=UTF-8'},body:operation.body,signal:activeController.signal});
        if (!response.ok) throw Error('http');
        const result=await response.json();
        if (id!==generation) return false;
        if (!result?.ok) {
          if (['invalid_key','inactive'].includes(result?.error)) {revoke(result.error);fallback=true;}
          else {
            const messages={invalid_proposal:'Проверьте поля: название, место, дату с годом 2027 и ссылку на источник.',
              proposals_not_configured:'Приём заявок ещё не настроен. Сообщите владельцу календаря.',
              proposal_limit:'Достигнут лимит: 10 заявок за час. Повторите позже.',busy:'Хранилище занято. Повторите отправку.'};
            proposal={status:'error',message:messages[result?.error]||'Не удалось отправить заявку. Повторите отправку.',
              retryable:!['invalid_proposal','invalid_request','request_conflict'].includes(result?.error)};
            if (!proposal.retryable) proposalOperation=null;
          }
        } else {
          if (result.proposal?.requestId!==operation.requestId||typeof result.proposal.duplicate!=='boolean') throw Error('receipt');
          proposalOperation=null;proposal={status:'success',message:'Заявка отправлена. Владелец проверит её перед добавлением в календарь.',retryable:false};success=true;
        }
      } catch {
        if (id!==generation) return false;
        proposal={status:'error',message:'Не удалось получить подтверждение. Не закрывайте страницу; нажмите «Повторить отправку» — второй заявки не будет.',retryable:true};
      } finally {
        clearTimer(timer);
        if (id===generation) {writing=false;controller=null;notify();if (fallback) await refresh();}
      }
      return success;
    }
    function syncStorage() {
      if (key&&stored(keyName)!==key) return logout({keepStoredKey:true});
    }
    return {state,refresh,logout,acknowledge,write,submitProposal,syncStorage};
  }
  return {keyName,introName,publicCacheName,privateCacheName,maxCacheAge,takeLink,normalize,create};
})();
