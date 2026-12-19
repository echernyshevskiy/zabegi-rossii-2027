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
    const invitations=parts.filter(p=>p.startsWith('join='));
    if (!tokens.length&&!invitations.length) return {found:false};
    const rest=parts.filter(p=>!p.startsWith('key=')&&!p.startsWith('join='));
    history.replaceState(history.state,'',location.pathname+location.search+(rest.length?'#'+rest.join('&'):''));
    let key,invite;
    try {key=decodeURIComponent(tokens[0].slice(4));} catch {}
    try {invite=decodeURIComponent(invitations[0].slice(5));} catch {}
    return {found:tokens.length>0,key:tokens.length===1&&validKey(key)&&!invitations.length?key:null,
      invitationFound:invitations.length>0,invite:invitations.length===1&&validKey(invite)&&!tokens.length?invite:null};
  }
  function normalize(data,privateRead) {
    if (!data||data.protocol!=='team-marks-v1'||data.ok!==true||!data.races||typeof data.races!=='object'||Array.isArray(data.races)) throw Error('response');
    const awaiting=privateRead&&data.me?.status==='pending',withNames=privateRead&&!awaiting;
    function group(value) {
      if (!value||!Number.isSafeInteger(value.count)||value.count<0||value.count>10000) throw Error('group');
      const result={count:value.count};
      if (withNames) {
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
      if (withNames) {
        const buyers=new Set(item.run.members.map(p=>p.id));
        if (item.want.members.some(p=>buyers.has(p.id))) throw Error('duplicate_buyer');
      }
      races[id]=item;
    }
    let me=null;
    if (privateRead) {
      if (!data.me||!positive(data.me.id)||typeof data.me.nick!=='string'||data.me.nick.length>200) throw Error('identity');
      if (data.me.status!==undefined&&!['active','pending'].includes(data.me.status)) throw Error('identity_status');
      me={id:data.me.id,nick:data.me.nick};
      if (awaiting) me.status='pending';
    } else if (data.me||data.own) throw Error('public_identity');
    const own=[];
    if (privateRead&&data.own!==undefined) {
      if (!Array.isArray(data.own)) throw Error('own');
      if (awaiting&&data.own.length) throw Error('pending_own');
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
    return {races,me,own,supportPoints,writable:privateRead&&!awaiting&&Array.isArray(data.own)};
  }
  function timeUuid(time,random) {
    const stamp=Math.floor(time).toString(16).padStart(12,'0');
    return stamp.slice(0,8)+'-'+stamp.slice(8)+'-7'+random.slice(15,18)+random.slice(18);
  }
  function create(options) {
    const {endpoint,storage,location,history,fetch:fetcher,onChange=()=>{},now=Date.now,clock=()=>typeof performance==='undefined'?now():performance.now(),
      setTimer=setTimeout,clearTimer=clearTimeout,Controller=AbortController,uuid=()=>timeUuid(now(),crypto.randomUUID()),diagnostics=null,onRequest=()=>{},onPendingMarks=()=>true,finishNavigation=(token,data)=>diagnostics?.finish(token,data)}=options;
    let key=null,intro=false,persistent=true,phase='idle',snapshot=null,accessError='',generation=0,pending=null,controller=null;
    let own=[],memberId=null,writing=false,cached=false,syncError='';
    // loadedAt — когда сервер отдал показанные отметки; missed — сколько чтений подряд после этого сорвалось.
    let loadedAt=null,missed=0,quietRead=false;
    let proposal={status:'idle',message:'',retryable:false},proposalOperation=null;
    let invite=null,joining=false,knownPending=false,joinState={found:false,status:'idle',message:''};
    const operations=new Map(),confirmedPins=new Map();
    let reconcileScheduled=false;
    const token=mark=>mark.raceId+':'+mark.kind+':'+(mark.distanceId??null);
    function requestStarted(){try{onRequest();}catch{}}
    function save(name,value) {try {if (value===null) storage.removeItem(name);else storage.setItem(name,value);return true;} catch {persistent=false;return false;}}
    function stored(name) {try {return storage.getItem(name);} catch {persistent=false;return null;}}
    function loadCache(name,owner) {
      try {
        const entry=JSON.parse(stored(name));
        if (!entry) return null;
        if (entry.endpoint!==endpoint||entry.key!==owner||!Number.isFinite(entry.at)||
            now()<entry.at||now()-entry.at>=maxCacheAge) throw Error('expired');
        const copy=normalize(entry.data,Boolean(owner));
        loadedAt=entry.at;return copy;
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
      if (link.invitationFound) {
        invite=link.invite;
        joinState={found:true,status:invite?'idle':'error',message:invite?'':'Приглашение некорректно. Попросите владельца прислать новую ссылку.'};
      }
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
      knownPending=snapshot?.me?.status==='pending';
      if (snapshot) {snapshot.writable=false;own=snapshot.own;cached=true;}
    }
    function hasPending() {return [...operations.values()].some(op=>op.status!=='error');}
    function projected() {
      const marks=new Map(own.map(mark=>[token(mark),mark])),changed=new Set();
      for (const mark of [...confirmedPins.values(),...[...operations.values()].filter(op=>op.status!=='error').map(op=>op.mark)]) {
        const name=token(mark);changed.add(String(mark.raceId));
        if (mark.state==='поставить') marks.set(name,{raceId:mark.raceId,kind:mark.kind,distanceId:mark.distanceId});
        else marks.delete(name);
      }
      const visibleOwn=[...marks.values()];
      if (!snapshot?.me||!changed.size) return {snapshot,own:visibleOwn};
      const races={...snapshot.races},me=snapshot.me;
      function group(base,present) {
        const members=(base?.members||[]).filter(member=>member.id!==me.id);
        if (present) members.push({...me});
        return {count:members.length,members};
      }
      for (const id of changed) {
        const base=races[id]||{distances:{}},mine=visibleOwn.filter(mark=>String(mark.raceId)===id);
        const bought=mine.filter(mark=>mark.kind==='купил'),distances={...base.distances};
        for (const distance of new Set([...Object.keys(distances),...bought.map(mark=>String(mark.distanceId))])) {
          distances[distance]=group(distances[distance],bought.some(mark=>String(mark.distanceId)===distance));
        }
        races[id]={want:group(base.want,!bought.length&&mine.some(mark=>mark.kind==='хочу')),
          run:group(base.run,Boolean(bought.length)),distances};
      }
      return {snapshot:{...snapshot,races,own:visibleOwn},own:visibleOwn};
    }
    function state() {
      const visible=projected();
      return {enabled:Boolean(endpoint),phase,me:snapshot?.me||null,...visible,memberId,
        writing:writing||joining||hasPending(),proposalBusy:writing||joining,proposal,join:{...joinState,available:Boolean(invite)},awaiting:knownPending,
        operations:[...operations.values()].map(({mark,status,message})=>({mark:{...mark},status,message})),
        hasKey:Boolean(key),intro,persistent,accessError,cached,syncError,loadedAt,missed};
    }
    function settle(op,success) {for (const resolve of op.waiters.splice(0)) resolve(success);}
    function finishMeasurement(op,result,timing) {
      if (op.measurement) diagnostics.finish(op.measurement,{result,timing,details:op.details});
      op.measurement=null;
    }
    function cancelOperations() {
      for (const op of operations.values()) {op.controller?.abort();finishMeasurement(op,2);settle(op,false);}
      operations.clear();confirmedPins.clear();
    }
    function failWaiting() {
      for (const op of operations.values()) if (!op.running&&op.status!=='error') {
        op.status='error';op.message='Не удалось сохранить: вход не подтверждён. Повторите чтение, затем сохранение.';
        finishMeasurement(op,0);settle(op,false);
      }
    }
    function flushWaiting() {
      for (const op of operations.values()) if (!op.running&&op.status!=='error') schedule(op);
    }
    function reconcile() {
      if (reconcileScheduled||hasPending()||!confirmedPins.size||[...operations.values()].some(op=>op.status==='error')) return;
      reconcileScheduled=true;
      Promise.resolve().then(()=>{reconcileScheduled=false;if (!hasPending()&&key) refresh({source:'reconcile'});});
    }
    function accept(data,privateRead) {
      const next=normalize(data,privateRead);
      if (privateRead&&memberId!==null&&next.me.id!==memberId) throw Error('identity_changed');
      if (next.me?.status==='pending'&&operations.size) {
        const local=[...operations.values()].filter(op=>op.status!=='error').map(op=>({...op.mark}));
        cancelOperations();
        if (local.length&&!onPendingMarks(local)) accessError='Отметки остались только в этой вкладке: браузер не разрешил сохранить избранное.';
      }
      snapshot=next;own=next.own;memberId=next.me?.id??null;phase='ready';cached=false;syncError='';loadedAt=now();missed=0;
      knownPending=next.me?.status==='pending';
      storeCache(next);
    }
    function revoke(error) {
      cancelOperations();
      key=null;snapshot=null;own=[];memberId=null;intro=false;cached=false;syncError='';loadedAt=null;missed=0;
      knownPending=false;
      proposal={status:'idle',message:'',retryable:false};proposalOperation=null;
      save(keyName,null);save(introName,null);save(privateCacheName,null);
      accessError=error==='inactive'?'Ваш доступ отключён. Обратитесь к владельцу.':'Личная ссылка недействительна. Попросите новую у владельца.';
      phase='unavailable';
    }
    function notify() {onChange(state());}
    // Всё, что видно на странице: фоновое чтение без изменений ничего не перерисовывает.
    function visible() {return JSON.stringify({...state(),loadedAt:null,missed:missed>1});}
    // Фоновое чтение уступает отметке участника: его ответ уже не нужен.
    function dropQuietRead() {
      if (!pending||!quietRead) return;
      ++generation;controller?.abort();pending=null;controller=null;quietRead=false;
    }
    // Сбой связи не стирает показанное: остаётся последняя копия, но не старше суток и не чужая.
    function keepCopy(error) {
      const age=now()-loadedAt;
      if (snapshot&&loadedAt!==null&&age>=0&&age<maxCacheAge&&error?.message!=='identity_changed') {
        snapshot.writable=false;cached=true;return;
      }
      snapshot=null;own=[];cached=false;loadedAt=null;save(privateCacheName,null);
    }
    async function refresh({source='background'}={}) {
      if (!endpoint) return;
      if (writing||joining||hasPending()&&phase!=='idle'&&phase!=='unavailable') return;
      if (pending) return pending;
      const id=++generation,readKey=key,quiet=source==='auto'&&phase==='ready'&&!cached,before=quiet?visible():'';
      quietRead=quiet;
      const measurement=readKey&&source==='navigation'?diagnostics?.begin({action:1,navigation:true}):null;
      let diagnosticResult=0,diagnosticTiming;
      const readDetails={attempts:1,inFlightPeak:0,httpStatus:-1,failure:0,fetchMs:0,parseMs:0,phase:0,
        timerLagMs:-1,preRequestMs:-1,responseAtMs:-1,dataAtMs:-1,validateMs:-1,renderMs:0};
      let phaseStarted=clock();
      if (!quiet) {phase='loading';notify();}
      const activeController=new Controller();controller=activeController;
      const deadline=clock()+20000;
      const timer=setTimer(()=>{readDetails.failure=1;readDetails.timerLagMs=Math.max(0,clock()-deadline);activeController.abort();},20000);
      let publicFallback=false;
      pending=(async()=>{
        try {
          const url=new URL(endpoint);
          url.searchParams.set('read',String(now()));
          if (readKey) url.searchParams.set('key',readKey);
          requestStarted();readDetails.phase=1;readDetails.preRequestMs=phaseStarted=clock();
          const response=await fetcher(url.href,{method:'GET',mode:'cors',credentials:'omit',redirect:'follow',cache:'no-store',signal:activeController.signal});
          readDetails.fetchMs=Math.max(0,clock()-phaseStarted);readDetails.responseAtMs=clock();
          readDetails.httpStatus=response.status??(response.ok?200:0);readDetails.phase=2;phaseStarted=clock();
          if(activeController.signal.aborted)throw Error('abort');
          if (!response.ok) {readDetails.failure=3;throw Error('http');}
          let data;try{data=await response.json();}catch(e){if(!readDetails.failure)readDetails.failure=4;throw e;}
          readDetails.parseMs=Math.max(0,clock()-phaseStarted);readDetails.dataAtMs=clock();readDetails.phase=3;diagnosticTiming=data?.timing;
          readDetails.serverError=['busy','rate_limit','request_expired','request_clock','inactive','invalid_key','invalid_race','invalid_distance','request_conflict','storage_unavailable','fast_full','fast_backlog'].indexOf(data?.error)+1;
          if(activeController.signal.aborted)throw Error('abort');
          if (id!==generation) return;
          if (data?.ok===false&&['invalid_key','inactive'].includes(data.error)&&readKey) {
            readDetails.failure=6;revoke(data.error);publicFallback=true;
          } else {
            const validateStart=clock();accept(data,Boolean(readKey));confirmedPins.clear();readDetails.validateMs=Math.max(0,clock()-validateStart);readDetails.phase=4;
            diagnosticResult=1;diagnosticTiming=data.timing;
          }
        } catch (error) {
          if (id!==generation) return;
          if(readDetails.phase===1)readDetails.fetchMs=Math.max(0,clock()-phaseStarted);
          if(readDetails.phase===2)readDetails.parseMs=Math.max(0,clock()-phaseStarted);
          if(!readDetails.failure)readDetails.failure=activeController.signal.aborted?1:readDetails.phase===3?6:2;
          missed++;
          if (quiet&&error?.message!=='identity_changed') {
            // Отметки уже показаны и запись работает: один сорвавшийся фоновый запрос ничего не меняет.
          } else if (source==='reconcile'&&snapshot?.me) {
            phase='ready';syncError='Отметки подтверждены, но сверить общие данные не удалось. Повторите чтение.';
          } else {
            keepCopy(error);phase='unavailable';failWaiting();
          }
        } finally {
          clearTimer(timer);
          if (id===generation) {
            pending=null;controller=null;quietRead=false;const renderStart=clock();if (!quiet||visible()!==before) notify();readDetails.renderMs=Math.max(0,clock()-renderStart);flushWaiting();
            if (measurement) finishNavigation(measurement,{result:diagnosticResult,timing:diagnosticTiming,details:readDetails});
            if (publicFallback) return refresh();
          } else if (measurement) finishNavigation(measurement,{result:2,details:readDetails});
        }
      })();
      return pending;
    }
    function logout({keepStoredKey=false}={}) {
      ++generation;controller?.abort();pending=null;controller=null;
      cancelOperations();
      key=null;snapshot=null;own=[];memberId=null;writing=false;intro=false;accessError='';cached=false;syncError='';loadedAt=null;missed=0;
      knownPending=false;
      proposal={status:'idle',message:'',retryable:false};proposalOperation=null;
      joining=false;
      if (joinState.status==='saving'||joinState.status==='success') joinState={found:Boolean(invite),status:'idle',message:''};
      if (!keepStoredKey&&!save(keyName,null)) accessError='Не удалось удалить сохранённый ключ из браузера. Не используйте личную ссылку на общем устройстве до удаления ключа.';
      save(introName,null);
      if (!save(privateCacheName,null)) accessError+=' Не удалось удалить локальную копию данных участника. Очистите данные сайта в браузере.';
      phase='idle';notify();return refresh();
    }
    function schedule(operation) {
      if (operation.scheduled||operation.running) return;
      operation.scheduled=true;
      // Один микротакт объединяет быстрые нажатия; долговечной/офлайн-очереди нет.
      Promise.resolve().then(()=>{operation.scheduled=false;sendOperation(operation);});
    }
    function waitForBusy(signal,ms) {
      return new Promise((resolve,reject)=>{
        if (signal.aborted) {reject(Error('abort'));return;}
        const abort=()=>{clearTimer(timer);reject(Error('abort'));};
        const timer=setTimer(()=>{signal.removeEventListener('abort',abort);resolve();},ms);
        signal.addEventListener('abort',abort,{once:true});
      });
    }
    function write(mark,{retry=false}={}) {
      if (!endpoint||!key||writing||joining||knownPending) return Promise.resolve(false);
      if (!positive(mark.raceId)||!['хочу','купил'].includes(mark.kind)||!['поставить','снять'].includes(mark.state)||
        (mark.kind==='купил'?!positive(mark.distanceId):mark.distanceId!=null)) return Promise.resolve(false);
      const name=token(mark);let operation=operations.get(name);
      if (retry) {
        if (!operation||operation.status!=='error'||phase!=='ready'||memberId===null) return Promise.resolve(false);
      } else {
        if (phase==='unavailable'||operation?.status==='error') return Promise.resolve(false);
        if (!operation) {
          operation={mark:{raceId:mark.raceId,kind:mark.kind,distanceId:mark.distanceId??null,state:mark.state},
            status:'waiting',message:'Сохраняется…',body:null,waiters:[],running:false,revision:0};
          operations.set(name,operation);
        } else {operation.mark.state=mark.state;operation.revision++;}
      }
      finishMeasurement(operation,2);
      operation.measurement=diagnostics?.begin({action:operation.mark.state==='поставить'?2:3,kind:operation.mark.kind==='хочу'?1:2});
      operation.status=operation.running?'saving':'waiting';
      operation.message=memberId===null?'Сохраняется: ждём подтверждения входа…':'Сохраняется…';
      const promise=new Promise(resolve=>operation.waiters.push(resolve));
      notify();
      if (phase==='idle') refresh();
      else schedule(operation);
      return promise;
    }
    function traceId(id){let n=2166136261;for(const c of id)n=Math.imul(n^c.charCodeAt(0),16777619);return n>>>0;}
    async function sendOperation(operation) {
      const name=token(operation.mark);
      if (operations.get(name)===operation&&!operation.running&&operation.status!=='error') dropQuietRead();
      if (operations.get(name)!==operation||operation.running||operation.status==='error'||!key||writing||pending||phase!=='ready') return;
      if (!snapshot?.writable||memberId===null) {
        operation.status='error';operation.message='Не удалось сохранить. Обновите страницу: сервер не разрешил запись.';
        finishMeasurement(operation,0);settle(operation,false);notify();return;
      }
      operation.running=true;operation.status='saving';operation.message='Сохраняется…';
      const epoch=generation,sentRevision=operation.revision;
      if (!operation.body) operation.body=JSON.stringify({protocol:'team-marks-v1',key,requestId:uuid(),...operation.mark});
      const request=JSON.parse(operation.body),activeController=new Controller();operation.controller=activeController;
      const sentAt=clock(),deadline=sentAt+20000;
      const details=operation.details={attempts:0,inFlightPeak:0,httpStatus:-1,failure:0,fetchMs:0,parseMs:0,phase:0,
        timerLagMs:-1,busyReplies:0,serverError:0,trace:traceId(request.requestId),traceAt:request.requestId[14]==='7'?Math.floor(parseInt(request.requestId.slice(0,8)+request.requestId.slice(9,13),16)/1000):-1};
      const active=[...operations.values()].filter(op=>op.running);
      for(const op of active)if(op.details)op.details.inFlightPeak=Math.max(op.details.inFlightPeak,active.length);
      const timer=setTimer(()=>{details.failure=1;details.timerLagMs=Math.max(0,clock()-deadline);activeController.abort();},20000);
      let success=false,again=false,fallback=false,timing,phaseStarted=clock();
      notify();
      try {
        let data;
        for (let attempt=0;;attempt++) {
          if (activeController.signal.aborted) throw Error('abort');
          timing=undefined;details.httpStatus=-1;details.serverError=0;
          requestStarted();details.attempts++;details.phase=1;const fetchStart=phaseStarted=clock();
          const response=await fetcher(endpoint,{method:'POST',mode:'cors',credentials:'omit',redirect:'follow',cache:'no-store',
            headers:{'Content-Type':'text/plain;charset=UTF-8'},body:operation.body,signal:activeController.signal});
          details.fetchMs+=Math.max(0,clock()-fetchStart);details.httpStatus=response.status??(response.ok?200:0);details.phase=2;phaseStarted=clock();
          if(activeController.signal.aborted)throw Error('abort');
          if (!response.ok) {details.failure=3;throw Error('http');}
          details.phase=2;const parseStart=phaseStarted=clock();
          try{data=await response.json();}catch(e){if(!details.failure)details.failure=4;throw e;}
          details.parseMs+=Math.max(0,clock()-parseStart);timing=data?.timing;details.phase=3;
          if(activeController.signal.aborted)throw Error('abort');
          details.serverError=['busy','rate_limit','request_expired','request_clock','inactive','invalid_key','invalid_race','invalid_distance','request_conflict','storage_unavailable','fast_full','fast_backlog'].indexOf(data?.error)+1;
          if (epoch!==generation||operations.get(name)!==operation) return;
          // Только явный отказ busy: не более двух повторов с тем же телом/UUID.
          // Задержки входят в общий дедлайн 20 секунд; сетевой сбой сам не повторяется.
          if (data?.protocol==='team-marks-v1'&&data.ok===false&&data.error==='busy'&&attempt<2) {
            details.busyReplies++;operation.message='Хранилище занято. Ждём сохранения…';notify();
            details.phase=5;await waitForBusy(activeController.signal,500*(attempt+1));
            operation.message='Сохраняется…';
            continue;
          }
          break;
        }
        if (data?.ok===false&&['invalid_key','inactive'].includes(data.error)) {revoke(data.error);fallback=true;}
        else {
          if (!data?.ok) {
            details.failure=6;
            const storageMessages={request_expired:'Запрос устарел. Обновите страницу, проверьте отметку и нажмите её заново.',request_clock:'Проверьте дату и время устройства, затем обновите страницу.',busy:'Хранилище занято. Не удалось сохранить; нажмите «Повторить».',mark_limit:'Достигнут предел 150 отметок. Снимите ненужную отметку и нажмите «Повторить».',
              fast_backlog:'Журнал ожидает переноса в таблицу. Подождите минуту и нажмите «Повторить».',
              fast_full:'Быстрое хранилище заполнено. Сообщите владельцу: доступен возврат в режим таблицы.'};
            operation.message=storageMessages[data?.error]||(data?.error==='rate_limit'?'Не удалось сохранить. Подождите минуту и повторите.':
              ['invalid_race','invalid_distance'].includes(data?.error)?'Не удалось сохранить. Обновите страницу и проверьте дистанцию.':'Не удалось сохранить. Повторите запрос.');
            throw Error('rejected');
          }
          const receipt=data.receipt;
          if (!receipt||['requestId','raceId','kind','distanceId','state'].some(field=>receipt[field]!==request[field])) {details.failure=5;throw Error('receipt');}
          accept(data,true);timing=data.timing;
          const present=own.some(mark=>token(mark)===name);
          confirmedPins.set(name,{...operation.mark,state:present?'поставить':'снять'});
          // Если во время запроса желание изменилось, отправляется только последнее состояние.
          again=(operation.revision!==sentRevision||operation.mark.state!==request.state)&&
            (operation.mark.state==='поставить')!==present;
          operation.body=null;success=true;details.phase=4;
          if (!again) operations.delete(name);
        }
      } catch {
        if (epoch!==generation||operations.get(name)!==operation) return;
        if(details.phase===1)details.fetchMs+=Math.max(0,clock()-phaseStarted);
        if(details.phase===2)details.parseMs+=Math.max(0,clock()-phaseStarted);
        if(!details.failure)details.failure=activeController.signal.aborted?1:2;
        operation.status='error';
        if (!operation.message||operation.message==='Сохраняется…') operation.message='Не удалось сохранить. Ответ не подтверждён; нажмите «Повторить».';
      } finally {
        clearTimer(timer);operation.running=false;operation.controller=null;
        if (epoch===generation) {
          notify();
          if (!again) {finishMeasurement(operation,success?1:0,timing);settle(operation,success);}
          if (again) schedule(operation);
          if (fallback) await refresh();
          else if (success&&!again) reconcile();
        }
      }
    }
    function acknowledge() {intro=false;save(introName,'yes');notify();}
    async function submitProposal(data,{retry=false}={}) {
      if (!endpoint||!key||memberId===null||writing||joining||hasPending()||knownPending) return false;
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
        requestStarted();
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
    function personalLink() {
      if (!key) return null;
      try {
        const url=new URL(location.href||location.origin+location.pathname);
        url.search='';url.hash='key='+key;
        return url.href;
      } catch {return null;}
    }
    async function join(nick,website='') {
      if (!endpoint||!invite||key||joining||writing) return false;
      const originalNick=nick;
      nick=typeof nick==='string'?nick.trim():'';
      if (!nick||[...nick].length>40||/[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u206f]/.test(originalNick)||/^[=']/.test(nick)) {
        joinState={...joinState,status:'error',message:'Введите ник в Telegram от 1 до 40 знаков без служебных символов.'};notify();return false;
      }
      const id=++generation;controller?.abort();pending=null;
      const activeController=new Controller();controller=activeController;
      joining=true;joinState={found:true,status:'saving',message:'Вступаем в команду…'};notify();
      const timer=setTimer(()=>activeController.abort(),20000);
      let success=false;
      try {
        const response=await fetcher(endpoint,{method:'POST',mode:'cors',credentials:'omit',redirect:'follow',cache:'no-store',
          headers:{'Content-Type':'text/plain;charset=UTF-8'},
          body:JSON.stringify({protocol:'team-marks-v1',action:'join',invite,nick,website}),signal:activeController.signal});
        if (!response.ok) throw Error('http');
        const data=await response.json();
        if (id!==generation) return false;
        if (data?.protocol==='team-marks-v1'&&data.ok===false) {
          const messages={nick_taken:'Этот ник уже занят. Если это вы и вы потеряли ссылку — напишите владельцу в Telegram',
            invalid_nick:'Введите ник в Telegram от 1 до 40 знаков без служебных символов.',
            invalid_invitation:'Приглашение недействительно или закрыто. Попросите владельца прислать новое.',
            join_rate_limit:'Достигнут лимит: 30 вступлений за час. Повторите позже или напишите владельцу.',
            join_invitation_limit:'По этому приглашению уже вступили 30 человек. Попросите владельца создать новое.',
            join_pending_limit:'Слишком много участников ожидают одобрения. Напишите владельцу.',
            busy:'Хранилище занято. Повторите вступление.'};
          joinState={found:true,status:'error',message:messages[data.error]||'Не удалось вступить. Повторите позже или напишите владельцу.'};
        } else {
          if (data?.protocol!=='team-marks-v1'||data.ok!==true||!validKey(data.joined?.key)||!positive(data.me?.id)||
              data.me.nick!==nick||!['active','pending'].includes(data.me.status)) throw Error('response');
          key=data.joined.key;invite=null;
          save(keyName,key);save(introName,'yes');save(privateCacheName,null);intro=false;
          cancelOperations();memberId=null;own=[];accessError='';syncError='';cached=false;phase='idle';
          snapshot={races:{},supportPoints:[],me:{id:data.me.id,nick},own:[],writable:false};
          if (data.me.status==='pending') snapshot.me.status='pending';
          knownPending=data.me.status==='pending';
          joinState={found:true,status:'success',message:data.me.status==='pending'?'Вы вступили. Ожидаем одобрения владельца.':'Вы в команде. Сохраните личную ссылку.'};
          success=true;
        }
      } catch {
        if (id!==generation) return false;
        joinState={found:true,status:'error',message:'Подтверждение не получено. Вступление могло завершиться. Если ник уже занят, попросите владельца выдать личную ссылку; не создавайте другой ник.'};
      } finally {
        clearTimer(timer);
        if (id===generation) {joining=false;controller=null;notify();if (success) await refresh();}
      }
      return success;
    }
    return {state,refresh,logout,acknowledge,write,submitProposal,syncStorage,join,personalLink};
  }
  return {keyName,introName,publicCacheName,privateCacheName,maxCacheAge,takeLink,normalize,create};
})();
// Открытая страница сама перечитывает общие отметки, а после сбоя повторяет запрос.
// Скрытая вкладка и страница без действий молчат: у Apps Script общий суточный предел на всю команду.
const TeamAutoRefresh=(()=>{
  const interval=60000,retries=[5000,15000,30000],idleAfter=300000;
  function create({client,visible,now=Date.now,setTimer=setTimeout,clearTimer=clearTimeout}) {
    let timer=null,activeAt=now(),lastAt=now(),running=false,seen=0;
    const idle=()=>now()-activeAt>=idleAfter;
    function plan() {
      clearTimer(timer);timer=null;
      if (running||!visible()||idle()) return;
      const {missed}=client.state(),delay=missed?retries[missed-1]??interval:interval;
      timer=setTimer(read,Math.max(0,lastAt+delay-now()));
    }
    async function read() {
      clearTimer(timer);timer=null;
      if (running||!visible()||idle()) return;
      running=true;
      try {await client.refresh({source:'auto'});} finally {running=false;lastAt=now();plan();}
    }
    // Возврат на вкладку и появление связи — повод прочитать сразу.
    function wake() {activeAt=now();return read();}
    function activity() {const was=idle();activeAt=now();if (was) plan();}
    // Первый запрос уже идёт: refresh присоединится к нему, а не отправит второй.
    function start() {return client.state().phase==='loading'?read():plan();}
    // Сорваться может и чужой запрос: кнопка «Повторить», сверка после отметки. Повтор нужен и тогда.
    function observe({missed}) {
      if (missed===seen) return;
      seen=missed;
      if (!running) {lastAt=now();plan();}
    }
    return {start,wake,activity,plan,observe};
  }
  return {create,interval,retries,idleAfter};
})();
