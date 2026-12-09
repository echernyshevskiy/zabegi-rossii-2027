const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),crypto=require('node:crypto');
const assert=require('node:assert/strict'),{test}=require('node:test'),{harness}=require('./team-harness.cjs');
const context=vm.createContext({URL,AbortController,setTimeout,clearTimeout,crypto});
for(const file of ['team_wake.js','team_activity.js','team_diagnostics.js'])vm.runInContext(fs.readFileSync(path.join(__dirname,'../../work',file),'utf8'),context);
const api=vm.runInContext('TeamWake',context),readApi=vm.runInContext('TeamRead',context),diagApi=vm.runInContext('TeamDiagnostics',context);
const plain=v=>JSON.parse(JSON.stringify(v)),tick=()=>new Promise(r=>setImmediate(r));
function fixture(options={}){
 const values=options.values||new Map(),packets=[],timers=new Map();let time=1000000,allowed=true,held=false,failure=false,next=0;
 const storage={getItem:k=>values.get(k)||null,setItem:(k,v)=>values.set(k,v)};
 let locked=false;
 const locks=options.locks||{async request(name,opts,callback){if(locked)return callback(null);locked=true;try{return await callback({});}finally{locked=false;}}};
 const fetcher=async(url,init)=>{const p={url,init};packets.push(p);
   if(held)await new Promise((resolve,reject)=>{p.release=resolve;init.signal.addEventListener('abort',()=>reject(Error('abort')),{once:true});});
   if(failure)throw Error('network');return {ok:true,json:async()=>({protocol:'team-marks-v1',ok:true,awake:1})};};
 const opts={endpoint:'https://script.google.com/macros/s/test/exec',storage,locks,authorized:()=>allowed,fetch:fetcher,now:()=>time,
   setTimer(fn,ms){const id=++next;timers.set(id,{fn,ms});return id;},clearTimer:id=>timers.delete(id),...options};
 const wake=api.create(opts);
 return {wake,opts,values,storage,packets,timers,set time(v){time=v;},get time(){return time;},set allowed(v){allowed=v;},set held(v){held=v;},set failure(v){failure=v;}};
}
test('пробуждение без ключа, URL-параметров, cookies; минимум один запрос за пять минут',async()=>{
 const f=fixture();assert.equal(await f.wake.touch(),true);assert.equal(f.packets.length,1);
 assert.equal(f.packets[0].url,f.opts.endpoint);assert.deepEqual(JSON.parse(f.packets[0].init.body),{protocol:'team-marks-v1',action:'wake'});
 assert.equal(f.packets[0].init.credentials,'omit');assert.equal(f.wake.state().code,1);
 assert.equal(await f.wake.touch(),false);f.time+=300000;assert.equal(await f.wake.touch(),false);
 f.time++;assert.equal(await f.wake.touch(),true);assert.equal(f.packets.length,2);
});
test('гость и выключенное пробуждение запросов не делают',async()=>{
 const f=fixture();f.allowed=false;assert.equal(await f.wake.touch(),false);
 const off=api.create({...f.opts,disabled:true});assert.equal(await off.touch(),false);assert.equal(off.state().code,4);assert.equal(f.packets.length,0);
});
test('обычные обращения отодвигают следующее пробуждение, включая обращение в другой вкладке',async()=>{
 const f=fixture();assert.equal(await f.wake.touch(),true);f.time+=200000;
 const tab=api.create(f.opts);tab.noteRequest();f.time+=200000;assert.equal(await f.wake.touch(),false);
 f.time+=100001;assert.equal(await f.wake.touch(),true);
});
test('запуск обычного чтения сразу после touch не блокирует уже начатое пробуждение',async()=>{
 const f=fixture();const result=f.wake.touch();f.wake.noteRequest();assert.equal(await result,true);
});
test('две вкладки с общими Locks и localStorage отправляют один запрос',async()=>{
 const f=fixture();f.held=true;const tab=api.create(f.opts),a=f.wake.touch(),b=tab.touch();await tick();
 assert.equal(f.packets.length,1);f.packets[0].release();assert.deepEqual(await Promise.all([a,b]),[true,false]);
 assert.equal(await api.create(f.opts).touch(),false);
});
test('ошибка сети и истечение срока пробуждения не вызывают шторм повторов',async()=>{
 const f=fixture();f.failure=true;assert.equal(await f.wake.touch(),false);assert.equal(f.wake.state().code,3);
 assert.equal(await f.wake.touch(),false);assert.equal(f.packets.length,1);
 f.time+=300001;f.failure=false;f.held=true;const action=f.wake.touch();await tick();
 assert.equal(f.wake.state().code,2);for(const {fn}of f.timers.values())fn();
 assert.equal(await action,false);assert.equal(f.wake.state().code,3);assert.equal(f.timers.size,0);
});
test('нет хранилища или Locks — тихий отказ без неограниченной отправки',async()=>{
 const f=fixture();const blocked=api.create({...f.opts,storage:{getItem(){throw Error();},setItem(){throw Error();}}});
 assert.equal(await blocked.touch(),false);assert.equal(blocked.state().code,0);
 assert.equal(await api.create({...f.opts,locks:null}).touch(),false);assert.equal(f.packets.length,0);
});
test('некорректный ответ не засчитывается как успешное пробуждение',async()=>{
 const f=fixture({fetch:async()=>({ok:true,json:async()=>({ok:true,awake:1})})});
 assert.equal(await f.wake.touch(),false);assert.equal(f.wake.state().code,3);
});
test('отказ Web Locks не выходит наружу; будущая отметка времени не разрешает новые запросы',async()=>{
 const f=fixture({locks:{request(){throw Error('unsupported');}}});assert.equal(await f.wake.touch(),false);
 const g=fixture();await g.wake.touch();g.time-=100000;assert.equal(await g.wake.touch(),false);
});
for(const mode of ['sheet','fast'])test('сервер '+mode+': только чтение участников, без блокировки и долговечных записей',()=>{
 const h=harness();h.add(1,'PRIVATE');if(mode==='fast')h.ctx.enableTeamFastStore();h.cache.clear();
 const before=JSON.stringify(h.props);h.state.calls=[];h.state.busy=true;
 assert.deepEqual(h.post({protocol:'team-marks-v1',action:'wake'}),{protocol:'team-marks-v1',ok:true,awake:1});
 assert.equal(JSON.stringify(h.props),before);
 assert.deepEqual(h.state.calls.filter(c=>c.method==='getValues').map(c=>c.sheet),['Участники']);
 assert.equal(h.state.calls.some(c=>['setValues','setProperty','flush'].includes(c.method)),false);
 h.state.calls=[];h.post({protocol:'team-marks-v1',action:'wake'});assert.equal(h.state.calls.some(c=>c.method==='getValues'),false);
 h.state.now+=60000;h.state.calls=[];h.post({protocol:'team-marks-v1',action:'wake'});
 assert.deepEqual(h.state.calls.filter(c=>c.method==='getValues').map(c=>c.sheet),['Участники']);
});
test('прогрев использует тот же кэш, который читает fast; отзыв версии действует сразу',()=>{
 const h=harness(),key=h.add(1,'PRIVATE');h.ctx.enableTeamFastStore();h.cache.clear();
 h.post({protocol:'team-marks-v1',action:'wake'});h.state.calls=[];assert.equal(h.read(key).ok,true);
 assert.equal(h.state.calls.some(c=>c.method==='getValues'&&c.sheet==='Участники'),false);
 h.sheets.get('Участники').getRange(2,4).setValue('нет');h.ctx.teamInvalidate_();
 h.post({protocol:'team-marks-v1',action:'wake'});assert.equal(h.read(key).error,'inactive');
});
test('пробуждение отклоняет произвольные поля и не работает во время maintenance',()=>{
 const h=harness();assert.equal(h.post({protocol:'team-marks-v1',action:'wake',key:'SECRET'}).error,'invalid_request');
 h.props.TEAM_STORE='maintenance';assert.equal(h.post({protocol:'team-marks-v1',action:'wake'}).error,'busy');
});
test('сохранение завершается, пока пробуждение ещё ожидает ответа',async()=>{
 const h=harness(),key=h.add(1,'PRIVATE'),f=fixture();f.held=true;const wake=f.wake.touch();await tick();
 const client=readApi.create({endpoint:f.opts.endpoint,storage:{...f.storage,removeItem:k=>f.values.delete(k)},
   location:{hash:'#key='+key,pathname:'/',search:''},history:{replaceState(){}},onRequest:()=>f.wake.noteRequest(),
   fetch:async(url,init)=>({ok:true,json:async()=>init.method==='POST'?h.post(JSON.parse(init.body)):h.read(key)})});
 await client.refresh();assert.equal(await client.write({raceId:900001,kind:'хочу',distanceId:null,state:'поставить'}),true);
 assert.equal(h.read(key).own.length,1);assert.equal(f.wake.state().code,2);f.packets[0].release();assert.equal(await wake,true);
});
test('diag: состояние до действия не подменяется пробуждением, завершившимся позднее; только числа',()=>{
 const values=new Map(),storage={getItem:k=>values.get(k)||null,setItem:(k,v)=>values.set(k,v)};
 let status={code:2,age:-1};const d=diagApi.create({storage,device:'Android',clock:()=>100,wakeState:()=>status});
 const t=d.begin({action:1});status={code:1,age:20};d.finish(t,{result:1});
 const row=plain(d.state()).rows[0];assert.equal(row.wakeBefore,2);assert.equal(row.wakeAfter,1);assert.equal(row.wakeAgeMs,-1);
 const next=d.begin({action:2,kind:1});d.finish(next,{result:1});assert.equal(d.state().rows[1].wakeBefore,1);
 for(const row of JSON.parse(d.exportText()).rows)for(const value of Object.values(row))assert.equal(typeof value,'number');
 const saved=JSON.parse(values.get(diagApi.storageKey));saved.rows[0].wakeBefore='SECRET';storage.setItem(diagApi.storageKey,JSON.stringify(saved));
 assert.equal(diagApi.create({storage,device:'Android'}).state().rows[0].wakeBefore,-1);
});
