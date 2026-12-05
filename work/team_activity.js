// Только чтение общих данных. Ключ и пояснение — отдельно от локального избранного.
const TeamRead=(()=>{
  const keyName='russia-races-2027-team-key-v1',introName='russia-races-2027-team-privacy-v1';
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
    // Точки поддержки подключаются отдельно на этапе 5. Здесь их не показываем.
    return {races,me};
  }
  function create(options) {
    const {endpoint,storage,location,history,fetch:fetcher,onChange=()=>{},now=Date.now,
      setTimer=setTimeout,clearTimer=clearTimeout,Controller=AbortController}=options;
    let key=null,intro=false,persistent=true,phase='idle',snapshot=null,accessError='',generation=0,pending=null,controller=null;
    function save(name,value) {try {if (value===null) storage.removeItem(name);else storage.setItem(name,value);return true;} catch {persistent=false;return false;}}
    function stored(name) {try {return storage.getItem(name);} catch {persistent=false;return null;}}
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
    }
    function state() {return {enabled:Boolean(endpoint),phase,me:snapshot?.me||null,snapshot,
      hasKey:Boolean(key),intro,persistent,accessError};}
    function notify() {onChange(state());}
    async function refresh() {
      if (!endpoint) return;
      if (pending) return pending;
      const id=++generation,readKey=key;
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
            key=null;snapshot=null;intro=false;save(keyName,null);save(introName,null);
            accessError=data.error==='inactive'?'Ваш доступ отключён. Обратитесь к владельцу.':'Личная ссылка недействительна. Попросите новую у владельца.';
            phase='unavailable';publicFallback=true;
          } else {
            snapshot=normalize(data,Boolean(readKey));phase='ready';
          }
        } catch {
          if (id!==generation) return;
          snapshot=null;phase='unavailable';
        } finally {
          clearTimer(timer);
          if (id===generation) {
            pending=null;controller=null;notify();
            if (publicFallback) return refresh();
          }
        }
      })();
      return pending;
    }
    function logout() {
      ++generation;controller?.abort();pending=null;controller=null;
      key=null;snapshot=null;intro=false;accessError='';
      if (!save(keyName,null)) accessError='Не удалось удалить сохранённый ключ из браузера. Не используйте личную ссылку на общем устройстве до удаления ключа.';
      save(introName,null);
      phase='idle';notify();return refresh();
    }
    function acknowledge() {intro=false;save(introName,'yes');notify();}
    return {state,refresh,logout,acknowledge};
  }
  return {keyName,introName,takeLink,normalize,create};
})();
