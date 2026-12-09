const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),crypto=require('node:crypto');
const {test}=require('node:test'),assert=require('node:assert/strict'),{harness}=require('./team-harness.cjs');
const ctx=vm.createContext({URL,AbortController,setTimeout,clearTimeout,crypto});
for(const file of ['team_activity.js','team_diagnostics.js'])vm.runInContext(fs.readFileSync(path.join(__dirname,'../../work',file),'utf8'),ctx);
const api=vm.runInContext('TeamRead',ctx),diagApi=vm.runInContext('TeamDiagnostics',ctx),plain=x=>JSON.parse(JSON.stringify(x));
const mark={raceId:900001,kind:'хочу',distanceId:null,state:'поставить'},tick=()=>new Promise(r=>setImmediate(r));
function fixture(){
 const h=harness(),key=h.add(1,'SECRET_NICK'),storage=new Map(),timers=new Map(),posts=[];h.ctx.enableTeamFastStore();h.props.TEAM_TIMING='да';
 const store={getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)};
 const diagnostic=diagApi.create({storage:store,device:'Desktop',clock:()=>h.state.now});let mode='ok',next=0;
 const client=api.create({endpoint:'https://script.google.com/macros/s/test/exec',storage:store,
   location:{hash:'#key='+key,pathname:'/',search:''},history:{replaceState(){}},diagnostics:diagnostic,now:()=>h.state.now,
   setTimer(fn,ms){const id=++next;timers.set(id,{fn,ms});return id;},clearTimer:id=>timers.delete(id),
   fetch:async(url,init)=>{
    if(init.method!=='POST')return {ok:true,status:200,json:async()=>h.read(key)};
    const body=JSON.parse(init.body),p={body,init};posts.push(p);
    if(mode==='network')throw Error('network-secret');
    if(mode==='http')return {ok:false,status:429};
    if(mode==='html')return {ok:true,status:200,json:async()=>{throw SyntaxError('private-google-page');}};
    if(mode==='busyThenLost'){h.state.busy=true;const reply=h.post(body);h.state.busy=false;mode='lost';return {ok:true,status:200,json:async()=>reply};}
    const reply=h.post(body);if(mode==='lost'||mode==='hold')await new Promise((resolve,reject)=>{p.release=resolve;init.signal.addEventListener('abort',()=>reject(Error('abort')),{once:true});});
    return {ok:true,status:200,json:async()=>reply};
   }});
 return {h,key,client,diagnostic,timers,posts,set mode(v){mode=v;}};
}
test('тайм-аут при потерянном ответе: server мог завершить запись, UUID повторяется без дубля',async()=>{
 const f=fixture();await f.client.refresh();f.mode='lost';const action=f.client.write(mark);await tick();assert.equal(f.h.read(f.key).own.length,1);
 f.h.state.now+=20000;for(const {fn}of [...f.timers.values()])fn();assert.equal(await action,false);
 let row=plain(f.diagnostic.state()).rows.at(-1);assert.equal(row.failure,1);assert.equal(row.phase,1);assert.equal(row.fetchMs,20000);assert.equal(row.timerLagMs,0);assert.equal(row.httpStatus,-1);
 const logs=f.h.state.logs.map(JSON.parse).filter(x=>x.trace===row.trace);assert.ok(logs.some(x=>x.phase===3));assert.ok(logs.some(x=>x.phase===4));
 f.mode='ok';assert.equal(await f.client.write(mark,{retry:true}),true);assert.equal(f.posts[0].init.body,f.posts[1].init.body);
 assert.equal(f.h.ctx.teamFastRecord_(f.h.props,1).logs.length,1);
});
test('задержавшийся таймер виден отдельно от номинальных 20 секунд',async()=>{
 const f=fixture();await f.client.refresh();f.mode='lost';const action=f.client.write(mark);await tick();f.h.state.now+=37000;
 for(const {fn}of [...f.timers.values()])fn();assert.equal(await action,false);
 const row=plain(f.diagnostic.state()).rows.at(-1);assert.equal(row.ms,37000);assert.equal(row.timerLagMs,17000);assert.equal(row.failure,1);
});
for(const [mode,failure,httpStatus,phase]of [['network',2,-1,1],['http',3,429,2],['html',4,200,2]])test('диагностика отличает '+mode+' без записи сырых ответов',async()=>{
 const f=fixture();await f.client.refresh();f.mode=mode;assert.equal(await f.client.write(mark),false);
 const row=plain(f.diagnostic.state()).rows.at(-1);assert.equal(row.failure,failure);assert.equal(row.httpStatus,httpStatus);assert.equal(row.phase,phase);
 const output=f.diagnostic.exportText();for(const secret of [f.key,'SECRET_NICK','network-secret','private-google-page','script.google'])assert.equal(output.includes(secret),false);
 assert.equal(f.posts.length,1);
});
test('три параллельные записи фиксируют пик для каждой операции и не блокируют друг друга',async()=>{
 const f=fixture();await f.client.refresh();f.mode='hold';const actions=[mark,{...mark,kind:'купил',distanceId:11},{...mark,kind:'купил',distanceId:12}].map(m=>f.client.write(m));
 await tick();assert.equal(f.posts.length,3);for(const p of [...f.posts].reverse())p.release();assert.deepEqual(await Promise.all(actions),[true,true,true]);
 const rows=plain(f.diagnostic.state()).rows;assert.equal(rows.length,3);for(const row of rows){assert.equal(row.inFlightPeak,3);assert.equal(row.attempts,1);assert.equal(row.failure,0);assert.equal(row.phase,4);assert.equal(row.serverPhase,3);}
});
test('реальный отказ блокировки возвращает lockWaitMs=5000 даже на ошибке',()=>{
 const h=harness(),key=h.add(1);h.ctx.enableTeamFastStore();h.props.TEAM_TIMING='да';
 const get=h.ctx.LockService.getScriptLock;h.ctx.LockService.getScriptLock=()=>({...get(),tryLock(){h.state.now+=5000;return false;}});
 const request=h.make(key),r=h.post(request);assert.equal(r.error,'busy');assert.equal(r.timing.lockWaitMs,5000);assert.equal(r.timing.serverPhase,6);
 const logs=h.state.logs.map(JSON.parse);assert.deepEqual(logs.map(x=>x.phase),[0,1,6,5]);assert.equal(logs[0].trace,h.ctx.teamTraceId_(request.requestId));
 assert.equal(h.ctx.teamFastRecord_(h.props,1).logs.length,0);
});
test('серверная трасса выключена по умолчанию и никогда не содержит секретов/UUID',()=>{
 const h=harness(),key=h.add(1,'PRIVATE');h.ctx.enableTeamFastStore();h.post(h.make(key));assert.equal(h.state.logs.length,0);
 h.props.TEAM_TIMING='да';const req=h.make(key,{state:'снять'});assert.equal(h.post(req).ok,true);
 for(const line of h.state.logs){assert.ok(Object.values(JSON.parse(line)).every(x=>typeof x==='number'));for(const secret of [key,'PRIVATE',req.requestId])assert.equal(line.includes(secret),false);}
});
test('попадание/промах компактного кэша явно видны в timing и числовом diag',async()=>{
 const f=fixture();await f.client.refresh();for(const k of f.h.cache.keys())if(k.startsWith('fh2:'))f.h.cache.delete(k);
 await f.client.write(mark);assert.equal(f.diagnostic.state().rows[0].historyHit,0);
 await f.client.write({...mark,state:'снять'});assert.equal(f.diagnostic.state().rows[1].historyHit,1);
 assert.ok(f.diagnostic.state().rows.every(r=>r.historyCache>=0));
});
test('после busy тайм-аут новой попытки не наследует HTTP/серверное время старого ответа',async()=>{
 const f=fixture();await f.client.refresh();f.mode='busyThenLost';const action=f.client.write(mark);await tick();
 for(const {fn,ms}of [...f.timers.values()])if(ms===500)fn();await tick();assert.equal(f.posts.length,2);
 f.h.state.now+=20000;for(const {fn,ms}of [...f.timers.values()])if(ms===20000)fn();assert.equal(await action,false);
 const row=plain(f.diagnostic.state()).rows.at(-1);assert.equal(row.failure,1);assert.equal(row.busyReplies,1);assert.equal(row.attempts,2);
 assert.equal(row.httpStatus,-1);assert.equal(row.serverMs,-1);assert.equal(row.serverError,0);
});
