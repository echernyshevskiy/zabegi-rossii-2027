// Диагностика хранит только разрешённые числа. Ответы API и личные данные сюда не передаются.
const TeamDiagnostics=(()=>{
  const storageKey='russia-races-2027-team-diag-v1',limit=200;
  const stepNames=['config','open','recovery','people','catalog','marks','journal','persist','snapshot','points','fastRead','fastWrite','commit','history','summary','historyCache'];
  const number=value=>typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=1e12?Math.round(value):-1;
  const device=value=>['Android','iPhone','iPad','Desktop'].includes(value)?value:'Desktop';
  function enabled(hash) {return String(hash).replace(/^#/,'').split(/[&?]/).includes('diag');}
  function mode(hash) {
    const parts=String(hash).replace(/^#/,'').split(/[&?]/);
    return enabled(hash)?1+(parts.includes('nowake')?2:0)+(parts.includes('lateentry')?4:0):0;
  }
  // Навигация по странице сохраняет только разрешённые флаги замеров, без секретов.
  function anchor(hash) {
    return String(hash).replace(/^#/,'').split(/[&?]/).find(part=>['about','catalog','map-title','calendar-month','filters'].includes(part))||'';
  }
  function withAnchor(hash,target) {
    const flags=enabled(hash)?String(hash).replace(/^#/,'').split(/[&?]/).filter(part=>['diag','nowake','lateentry'].includes(part)):[];
    return '#'+[target,...new Set(flags)].join('&');
  }
  function deviceType(navigator) {
    const agent=navigator.userAgent||'';
    return /Android/i.test(agent)?'Android':/iPhone/i.test(agent)?'iPhone':
      /iPad/i.test(agent)||(/Macintosh/i.test(agent)&&navigator.maxTouchPoints>1)?'iPad':'Desktop';
  }
  function cleanRow(row) {
    if (!row||![1,2,3].includes(row.action)||![0,1,2].includes(row.kind)||
        ![0,1].includes(row.stage)||![0,1,2].includes(row.result)||number(row.ms)<0) return null;
    const result={stage:row.stage,action:row.action,kind:row.kind,cold:row.action===1&&row.cold===1?1:0,
      result:row.result,ms:number(row.ms),serverMs:number(row.serverMs),lockWaitMs:number(row.lockWaitMs)};
    for(const name of ['wakeBefore','wakeAfter'])result[name]=[-1,0,1,2,3,4].includes(row[name])?row[name]:-1;
    result.wakeAgeMs=number(row.wakeAgeMs);
    for(const name of ['attempts','inFlightPeak','httpStatus','failure','fetchMs','parseMs','phase','timerLagMs','busyReplies','serverError','trace','traceAt','historyHit','serverPhase'])result[name]=number(row[name]);
    for(const name of ['documentMs','documentWaitMs','documentTransferMs','domReadyMs','navigationType','preRequestMs','responseAtMs','dataAtMs','readyAtMs','validateMs','renderMs','uiWaitMs','initialRenderMs','earlyRead','documentTransferBytes','documentEncodedBytes','documentDecodedBytes','catalogView'])result[name]=number(row[name]);
    for (const name of stepNames) result[name]=number(row[name]);
    return result;
  }
  function create({storage,device:type,clock=()=>performance.now(),onChange=()=>{},wakeState=()=>({code:-1,age:-1})}) {
    let stage=0,rows=[],persistent=true;
    try {
      const saved=JSON.parse(storage.getItem(storageKey));
      if (saved?.version===1) {
        stage=saved.stage===1?1:0;
        rows=Array.isArray(saved.rows)?saved.rows.slice(-limit).map(cleanRow).filter(Boolean):[];
      }
    } catch {persistent=false;}
    type=device(type);
    const active=new Set();
    function state() {return {stage,rows:rows.map(row=>({...row})),persistent};}
    function changed() {
      try {storage.setItem(storageKey,JSON.stringify({version:1,stage,rows}));} catch {persistent=false;}
      try {onChange(state());} catch { /* Панель не может прервать сохранение отметки. */ }
    }
    function wake(){try{return wakeState()||{};}catch{return {};}}
    function begin({action,kind=0,navigation=false}) {
      const status=wake();
      const token={stage,action,kind,start:navigation?0:clock(),wakeBefore:status.code,wakeAgeMs:status.age};active.add(token);return token;
    }
    function finish(token,{result,timing,details}={}) {
      if (!active.delete(token)) return;
      const row=cleanRow({...token,...details,historyHit:timing?.historyHit,serverPhase:timing?.serverPhase,wakeAfter:wake().code,cold:0,result,ms:Math.max(0,clock()-token.start),
        serverMs:timing?.serverMs,lockWaitMs:timing?.lockWaitMs,
        ...Object.fromEntries(stepNames.map(name=>[name,timing?.steps?.[name]]))});
      if (row) {rows.push(row);rows=rows.slice(-limit);changed();}
    }
    function setCold(index,value) {if (rows[index]?.action===1) {rows[index].cold=value?1:0;changed();}}
    function setStage(value) {stage=value===1?1:0;changed();}
    function clear() {rows=[];changed();}
    function exportText() {
      // Повторный белый список: даже испорченная запись в памяти не попадёт в буфер.
      return JSON.stringify({version:1,device:type,rows:rows.map(cleanRow).filter(Boolean)},null,2);
    }
    return {state,begin,finish,setCold,setStage,clear,exportText};
  }
  return {enabled,mode,anchor,withAnchor,deviceType,create,storageKey};
})();
