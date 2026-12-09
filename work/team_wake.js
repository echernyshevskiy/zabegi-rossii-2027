// Необязательное пробуждение; общая отметка никогда не ждёт этот запрос.
const TeamWake=(()=>{
  const storageKey='russia-races-2027-team-wake-v1',interval=300000;
  function create({endpoint,storage,fetch:fetcher,authorized,locks,disabled=false,now=Date.now,
    setTimer=setTimeout,clearTimer=clearTimeout,Controller=AbortController}) {
    function read() {
      const data=JSON.parse(storage.getItem(storageKey)||'{}'),result={};
      for(const name of ['attemptAt','accessAt','successAt','result']) {
        const n=data[name]??0;if(!Number.isSafeInteger(n)||n<0)throw Error('storage');result[name]=n;
      }
      return result;
    }
    function save(data){storage.setItem(storageKey,JSON.stringify(data));}
    function noteRequest(){try{const d=read();d.accessAt=Math.max(d.accessAt,now());save(d);}catch{}}
    function state() {
      if(disabled)return {code:4,age:-1};
      try {
        const d=read(),age=now()-d.successAt;
        if(d.result===1&&now()-d.attemptAt>=0&&now()-d.attemptAt<10000)return {code:2,age:-1};
        if(d.result===2&&d.successAt>0&&age>=0&&age<=interval)return {code:1,age};
        return {code:d.result===3?3:0,age:-1};
      }catch{return {code:0,age:-1};}
    }
    async function touch() {
      try {
        if(disabled||!endpoint||!authorized()||!locks?.request)return false;
        const started=now(),observed=read();
        if(Math.max(observed.attemptAt,observed.accessAt)>started||
          started-Math.max(observed.attemptAt,observed.accessAt)<=interval)return false;
        // Между вкладками запрос не ставится в очередь. Нет Locks/хранилища — тихий отказ.
        const claimed=await locks.request(storageKey,{mode:'exclusive',ifAvailable:true},lock=>{
          if(!lock||!authorized())return false;
          const d=read();
          if(d.attemptAt>started||started-d.attemptAt<=interval)return false;
          if(d.accessAt>observed.accessAt&&d.accessAt<started)return false;
          d.attemptAt=started;d.accessAt=Math.max(d.accessAt,started);d.result=1;save(d);return true;
        });
        if(!claimed)return false;
        const controller=new Controller(),timer=setTimer(()=>controller.abort(),10000);
        let success=false;
        try {
          const reply=await fetcher(endpoint,{method:'POST',mode:'cors',credentials:'omit',redirect:'follow',cache:'no-store',
            headers:{'Content-Type':'text/plain;charset=UTF-8'},body:JSON.stringify({protocol:'team-marks-v1',action:'wake'}),signal:controller.signal});
          if(reply.ok){const data=await reply.json();success=data?.protocol==='team-marks-v1'&&data.ok===true&&data.awake===1;}
        }catch{}finally{clearTimer(timer);}
        const d=read();
        if(d.attemptAt===started){d.result=success?2:3;if(success)d.successAt=now();save(d);}
        return success;
      }catch{return false;}
    }
    return {touch,noteRequest,state};
  }
  return {create,storageKey,interval};
})();
