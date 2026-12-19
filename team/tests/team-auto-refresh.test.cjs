const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
const {test}=require('node:test');
const context=vm.createContext({URL,AbortController,setTimeout,clearTimeout,crypto:globalThis.crypto});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../../work/team_activity.js'),'utf8')+'\nglobalThis.api=TeamRead;globalThis.Auto=TeamAutoRefresh;',context);
const {api,Auto}=context;
const key='a'.repeat(64),endpoint='https://script.google.com/macros/s/test/exec';
const member=(own=[],id=1)=>({protocol:'team-marks-v1',ok:true,me:{id,nick:'А'},own,races:{2:{
  want:{count:1,members:[{id:2,nick:'Б'}]},run:{count:0,members:[]},distances:{}}}});
const reply=value=>({ok:true,json:async()=>structuredClone(value)});
function fixture(fetch,options={}) {
  const values=options.values||new Map([[api.keyName,key],[api.introName,'yes']]),states=[],clock={at:1000};
  const client=api.create({endpoint,storage:{getItem:k=>values.get(k)||null,setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)},
    location:{pathname:'/',search:'',hash:''},history:{},now:()=>clock.at,clock:()=>clock.at,onChange:s=>states.push(s),fetch:async(...args)=>fetch(...args)});
  return {client,states,values,clock};
}
test('фоновое чтение без новостей не перерисовывает страницу, новая отметка видна сразу',async()=>{
  let data=member();const h=fixture(()=>reply(data));await h.client.refresh();
  const before=h.states.length;h.clock.at+=60000;await h.client.refresh({source:'auto'});
  assert.equal(h.states.length,before);assert.equal(h.client.state().loadedAt,61000);
  data=member([{raceId:2,kind:'хочу',distanceId:null}]);await h.client.refresh({source:'auto'});
  assert.equal(h.states.length,before+1);assert.equal(h.client.state().own.length,1);
  assert.ok(h.states.slice(before).every(s=>s.phase==='ready'));
});
test('сорвавшееся фоновое чтение оставляет отметки и запись; второй сбой подряд виден',async()=>{
  let fail=false;const h=fixture(()=>{if(fail)throw Error('net');return reply(member());});await h.client.refresh();
  const before=h.states.length;fail=true;
  await h.client.refresh({source:'auto'});assert.equal(h.states.length,before);assert.equal(h.client.state().phase,'ready');
  assert.equal(h.client.state().snapshot.writable,true);
  await h.client.refresh({source:'auto'});assert.equal(h.states.length,before+1);assert.equal(h.client.state().missed,2);
  fail=false;await h.client.refresh({source:'auto'});assert.equal(h.states.length,before+2);assert.equal(h.client.state().missed,0);
});
test('первый запрос не ответил: копия остаётся, но старше суток и чужая — нет',async()=>{
  const first=fixture(()=>reply(member([{raceId:2,kind:'хочу',distanceId:null}])));await first.client.refresh();
  const next=fixture(()=>{throw Error('net');},{values:new Map(first.values)});await next.client.refresh();
  assert.equal(next.client.state().phase,'unavailable');assert.equal(next.client.state().own.length,1);assert.equal(next.client.state().loadedAt,1000);
  next.clock.at+=api.maxCacheAge;await next.client.refresh({source:'auto'});
  assert.equal(next.client.state().snapshot,null);assert.equal(next.client.state().own.length,0);assert.equal(next.values.has(api.privateCacheName),false);
  let id=1;const other=fixture(()=>reply(member([],id)));await other.client.refresh();id=2;await other.client.refresh({source:'auto'});
  assert.equal(other.client.state().me,null);assert.equal(other.values.has(api.privateCacheName),false);
});
test('отключённый доступ стирает копию и при фоновом чтении',async()=>{
  let off=false;const h=fixture(url=>reply(!off?member():new URL(url).searchParams.has('key')?{ok:false,error:'inactive'}:
    {protocol:'team-marks-v1',ok:true,races:{}}));
  await h.client.refresh();off=true;await h.client.refresh({source:'auto'});
  assert.equal(h.client.state().me,null);assert.equal(h.client.state().hasKey,false);assert.equal(h.values.has(api.privateCacheName),false);
});
test('отметка участника не ждёт фоновое чтение и не портится его поздним ответом',async()=>{
  let late,hang=false;const mark={raceId:2,kind:'хочу',distanceId:null};
  const h=fixture((url,init)=>{
    if(init.method==='POST'){const {requestId,...body}=JSON.parse(init.body);
      return reply({...member([mark]),receipt:{requestId,raceId:body.raceId,kind:body.kind,distanceId:body.distanceId,state:body.state}});}
    if(hang){hang=false;return new Promise(r=>late=r);}
    return reply(member(h.saved?[mark]:[]));
  });
  await h.client.refresh();hang=true;const quiet=h.client.refresh({source:'auto'});h.saved=true;
  assert.equal(await h.client.write({...mark,state:'поставить'}),true);
  late(reply(member()));await quiet;await new Promise(r=>setImmediate(r));
  assert.equal(h.client.state().own.length,1);assert.equal(h.client.state().operations.length,0);
});
function auto(missed=0) {
  const h={at:0,visible:true,missed,reads:[],timer:null};
  h.client={state:()=>({phase:h.phase||'ready',missed:h.missed}),refresh:async o=>{assert.equal(o.source,'auto');h.reads.push(h.at);}};
  h.auto=Auto.create({client:h.client,visible:()=>h.visible,now:()=>h.at,setTimer:(run,ms)=>h.timer={run,due:h.at+ms},clearTimer:()=>{h.timer=null;}});
  h.until=async time=>{while(h.timer&&h.timer.due<=time){const t=h.timer;h.at=Math.max(h.at,t.due);h.timer=null;await t.run();}h.at=time;};
  return h;
}
test('раз в минуту, пока вкладка на экране; без действий пять минут — пауза, действие возобновляет',async()=>{
  const h=auto();h.auto.start();await h.until(3600000);
  assert.deepEqual(h.reads,[60000,120000,180000,240000]);assert.equal(h.timer,null);
  h.auto.activity();await h.until(h.at);assert.equal(h.reads.at(-1),3600000);
  h.visible=false;h.auto.plan();assert.equal(h.timer,null);await h.until(7200000);assert.equal(h.reads.length,5);
  h.visible=true;await h.auto.wake();assert.equal(h.reads.at(-1),7200000);
});
test('после сбоя повторы через 5, 15, 30 секунд, дальше раз в минуту',async()=>{
  for(const [missed,ms] of [[1,5000],[2,15000],[3,30000],[4,60000],[9,60000]]){
    const h=auto(missed);h.auto.start();assert.equal(h.timer.due,ms);
  }
  const h=auto();h.auto.start();h.at=40000;h.missed=1;h.auto.observe({missed:1});assert.equal(h.timer.due,45000);
  const first=auto();first.phase='loading';await first.auto.start();assert.deepEqual(first.reads,[0]);
});
