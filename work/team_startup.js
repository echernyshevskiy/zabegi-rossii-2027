// Один клиент/запрос на загрузку. До готовности интерфейса сохраняется только его состояние.
const TeamStartup=(()=>{
  function navigationNumbers(entry) {
    const result={documentMs:-1,documentWaitMs:-1,documentTransferMs:-1,domReadyMs:-1,navigationType:-1,documentTransferBytes:-1,documentEncodedBytes:-1,documentDecodedBytes:-1};
    if(!entry)return result;
    const valid=n=>typeof n==='number'&&Number.isFinite(n)&&n>=0;
    const delta=(end,start)=>valid(end)&&valid(start)&&end>0&&end>=start?end-start:-1;
    result.documentMs=delta(entry.responseEnd,entry.startTime);
    result.documentWaitMs=delta(entry.responseStart,entry.requestStart);
    result.documentTransferMs=delta(entry.responseEnd,entry.responseStart);
    result.domReadyMs=delta(entry.domContentLoadedEventEnd,entry.startTime);
    result.navigationType=['navigate','reload','back_forward'].indexOf(entry.type);
    // Размеры относятся только к документу. Ноль — измеренное значение, не доказательство кэша.
    if(valid(entry.responseEnd)&&entry.responseEnd>0)for(const [field,source] of [
      ['documentTransferBytes','transferSize'],['documentEncodedBytes','encodedBodySize'],['documentDecodedBytes','decodedBodySize']
    ])if(valid(entry[source]))result[field]=entry[source];
    return result;
  }
  function create({createClient=TeamRead.create,diagnostics,clock=()=>performance.now(),navigation=()=>null,
    early=true,onState=()=>{},view=()=>-1,...options}) {
    let listener=null,started=false,promise=null,renderStart=-1,renderEnd=-1;
    const completed=[];
    function finish(token,data,extra={}) {
      let nav={};try{nav=navigationNumbers(navigation());}catch{nav=navigationNumbers(null);}
      let catalogView=-1;try{catalogView=view();}catch{}
      diagnostics?.finish(token,{...data,details:{...data.details,...nav,earlyRead:early?1:0,catalogView,
        initialRenderMs:renderStart>=0&&renderEnd>=renderStart?renderEnd-renderStart:-1,
        ...extra,readyAtMs:clock()}});
    }
    const client=createClient({...options,clock,diagnostics,
      onChange:state=>{onState(state);if(listener)listener(state);},
      finishNavigation:(token,data)=>{
        if(listener)finish(token,data,{uiWaitMs:0});else completed.push({token,data,at:clock()});
      }});
    function start(){if(!started){started=true;promise=client.refresh({source:'navigation'});}return promise;}
    function attach(render) {
      if(listener)return;
      listener=render;const state=client.state();
      // Контроль повторяет прежний запуск: начальный idle не создаёт лишнюю отрисовку.
      if(!started&&state.phase==='idle')return;
      const at=clock();listener(state);const duration=Math.max(0,clock()-at);
      for(const item of completed.splice(0))finish(item.token,item.data,{
        uiWaitMs:Math.max(0,at-item.at),renderMs:Math.max(0,item.data.details?.renderMs||0)+duration});
    }
    return {client,start,attach,renderStart(){renderStart=clock();},renderEnd(){renderEnd=clock();}};
  }
  return {create,navigationNumbers};
})();

let teamStartup=null,teamStorage=null,teamDiagnostics=null,teamDiagRender=null,teamPendingMarksHandler=null;
if(teamConfig) {
  try{teamStorage=localStorage;}catch{teamStorage={getItem(){throw Error('storage');},setItem(){throw Error('storage');},removeItem(){throw Error('storage');}};}
  if(TeamDiagnostics.enabled(location.hash))teamDiagnostics=TeamDiagnostics.create({storage:teamStorage,
    device:TeamDiagnostics.deviceType(navigator),onChange:state=>{if(teamDiagRender)teamDiagRender(state);},wakeState:()=>teamWake?.state()});
  const early=!(TeamDiagnostics.enabled(location.hash)&&location.hash.replace(/^#/,'').split(/[&?]/).includes('lateentry'));
  teamStartup=TeamStartup.create({endpoint:teamConfig.endpoint,storage:teamStorage,location,history,
    fetch:(...args)=>fetch(...args),diagnostics:teamDiagnostics,early,onPendingMarks:marks=>teamPendingMarksHandler?.(marks)??false,
    view:()=>['list','map','month'].indexOf(document.getElementById('catalog')?.dataset.view),
    onRequest:()=>teamWake?.noteRequest(),navigation:()=>performance.getEntriesByType('navigation')[0],
    onState:state=>{teamReadState=state;teamActivity=Object.fromEntries(Object.entries(state.snapshot?.races||{}).map(([id,r])=>[id,{want:r.want.count,run:r.run.count}]));}});
  if(early)teamStartup.start();
}
