const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),crypto=require('node:crypto');
const assert=require('node:assert/strict'),{test}=require('node:test'),{harness}=require('./team-harness.cjs');
const context=vm.createContext({URL,AbortController,setTimeout,clearTimeout,crypto,teamConfig:null});
for(const f of ['team_activity.js','team_diagnostics.js','team_startup.js'])vm.runInContext(fs.readFileSync(path.join(__dirname,'../../work',f),'utf8'),context);
const startupApi=vm.runInContext('TeamStartup',context),diagApi=vm.runInContext('TeamDiagnostics',context),plain=x=>JSON.parse(JSON.stringify(x));
const tick=()=>new Promise(r=>setImmediate(r)),mark={raceId:900001,kind:'хочу',distanceId:null,state:'поставить'};
function fixture({early=true,hold=false,guest=false,pending=false,invitation=false,brokenStorage=false}={}){
 const h=harness(),key=guest?null:h.add(1,'PRIVATE',pending?'ожидает':'да'),values=new Map(),calls=[],states=[],pendingMarks=[];
 let time=1000,offline=false;
 const storage={getItem:k=>{if(brokenStorage)throw Error('denied');return values.get(k)||null;},setItem:(k,v)=>{if(brokenStorage)throw Error('denied');values.set(k,v);},removeItem:k=>values.delete(k)};
 const diag=diagApi.create({storage,device:'Desktop',clock:()=>time});
 const location={hash:invitation?'#join='+'a'.repeat(64)+'&diag':guest?'#diag':'#key='+key+'&diag',pathname:'/',search:''};
 const nav={startTime:0,requestStart:100,responseStart:200,responseEnd:300,domContentLoadedEventEnd:900,type:'reload',name:'https://private.example/#SECRET'};
 const startup=startupApi.create({endpoint:'https://script.google.com/macros/s/test/exec',storage,location,
  history:{replaceState(_,__,url){location.hash=url.includes('#')?'#'+url.split('#')[1]:'';}},early,diagnostics:diag,view:()=>2,
  clock:()=>time,now:()=>h.state.now,navigation:()=>nav,onState:s=>states.push(s),onPendingMarks:m=>{pendingMarks.push(...m);return true;},
  fetch:async(url,init)=>{
   const call={url,init};calls.push(call);
   if(hold&&init.method==='GET'){hold=false;await new Promise((resolve,reject)=>{call.release=resolve;init.signal.addEventListener('abort',()=>reject(Error('abort')),{once:true});});}
   time+=200;if(offline)throw Error('network-'+key);
   return {ok:true,status:200,json:async()=>{time+=50;return init.method==='GET'?h.read(new URL(url).searchParams.get('key')):h.post(JSON.parse(init.body));}};
  }});
 return {h,key,diag,startup,calls,states,pendingMarks,storage,values,location,nav,advance:n=>time+=n,get time(){return time;},set offline(v){offline=v;}};
}
test('запрос начинается до отрисовки и не дублируется при подключении интерфейса',async()=>{
 const f=fixture({hold:true});const request=f.startup.start();assert.equal(f.calls.length,1);
 f.startup.renderStart();f.advance(400);f.startup.renderEnd();f.startup.attach(()=>f.advance(7));
 assert.equal(f.startup.start(),request);assert.equal(f.calls.length,1);f.calls[0].release();await request;
 const row=plain(f.diag.state()).rows[0];assert.equal(row.earlyRead,1);assert.equal(row.catalogView,2);assert.equal(row.preRequestMs,1000);
 assert.equal(row.initialRenderMs,400);assert.equal(row.parseMs,50);assert.equal(row.renderMs,7);assert.equal(row.uiWaitMs,0);
 assert.equal(row.readyAtMs,row.ms);assert.equal(row.documentMs,300);assert.equal(row.documentWaitMs,100);assert.equal(row.navigationType,1);
});
test('ответ раньше интерфейса не завершает замер до появления подтверждённого состояния',async()=>{
 const f=fixture();await f.startup.start();assert.equal(f.diag.state().rows.length,0);assert.equal(f.startup.client.state().phase,'ready');
 f.startup.renderStart();f.advance(400);f.startup.renderEnd();let shown;
 f.startup.attach(state=>{shown=state.me.nick;f.advance(7);});
 const row=plain(f.diag.state()).rows[0];assert.equal(shown,'PRIVATE');assert.equal(row.uiWaitMs,400);assert.equal(row.renderMs,7);assert.equal(row.ms,1657);
 f.startup.attach(()=>assert.fail('second attachment'));assert.equal(f.diag.state().rows.length,1);assert.equal(f.calls.length,1);
});
test('контроль позднего входа измеряет отправку после отрисовки тем же клиентом',async()=>{
 const f=fixture({early:false});assert.equal(f.calls.length,0);f.startup.renderStart();f.advance(400);f.startup.renderEnd();const rendered=[];f.startup.attach(state=>rendered.push(state.phase));assert.equal(rendered.length,0);
 await f.startup.start();assert.deepEqual(rendered,['loading','ready']);const row=f.diag.state().rows[0];assert.equal(row.earlyRead,0);assert.equal(row.preRequestMs,1400);assert.equal(f.calls.length,1);
});
test('раннее нажатие ждёт только подтверждения входа и не теряется',async()=>{
 const f=fixture({hold:true});const reading=f.startup.start();f.startup.attach(()=>{});const writing=f.startup.client.write(mark);
 await tick();assert.equal(f.calls.filter(c=>c.init.method==='POST').length,0);f.calls[0].release();await reading;assert.equal(await writing,true);
 assert.equal(f.h.read(f.key).own.length,1);assert.equal(f.calls.filter(c=>c.init.method==='POST').length,1);
});
test('ошибка раннего входа показывается после подключения и не отправляет отметку сама',async()=>{
 const f=fixture({hold:true});const reading=f.startup.start();f.startup.attach(()=>{});const writing=f.startup.client.write(mark);f.offline=true;f.calls[0].release();await reading;
 assert.equal(await writing,false);assert.equal(f.startup.client.state().phase,'unavailable');assert.equal(f.diag.state().rows.find(r=>r.action===1).failure,2);
 f.offline=false;const p=f.startup.client.refresh();await p;assert.equal(f.calls.filter(c=>c.init.method==='POST').length,0);
});
test('гость/приглашение не получают личную сводку и не вызывают автоматическое вступление',async()=>{
 for(const invitation of [false,true]){
  const f=fixture({guest:true,invitation});await f.startup.start();f.startup.attach(()=>{});
  assert.equal(f.calls.length,1);assert.equal(new URL(f.calls[0].url).searchParams.has('key'),false);
  assert.equal(f.diag.state().rows.length,0);assert.equal(f.startup.client.state().me,null);assert.equal(f.startup.client.state().join.found,invitation);
  assert.equal(JSON.stringify(f.startup.client.state()).includes('a'.repeat(64)),false);
 }
});
test('ожидающий участник сохраняет раннее желание локально, не отправляет его в общие отметки',async()=>{
 const f=fixture({pending:true,hold:true});const reading=f.startup.start();f.startup.attach(()=>{});const writing=f.startup.client.write(mark);
 f.calls[0].release();await reading;assert.equal(await writing,false);assert.equal(f.startup.client.state().awaiting,true);
 assert.equal(f.pendingMarks.length,1);assert.equal(f.calls.filter(c=>c.init.method==='POST').length,0);
});
test('выход/смена ключа отменяют ранний ответ до подключения интерфейса',async()=>{
 const f=fixture({hold:true});const reading=f.startup.start();const leaving=f.startup.client.logout();await reading;
 await tick();await leaving;let shown;f.startup.attach(s=>shown=s);
 assert.equal(shown.me,null);assert.equal(shown.hasKey,false);assert.equal(f.diag.state().rows[0].result,2);
});
test('запрет хранилища не мешает входу по ссылке в текущей вкладке',async()=>{
 const f=fixture({brokenStorage:true});await f.startup.start();f.startup.attach(()=>{});assert.equal(f.startup.client.state().me.nick,'PRIVATE');assert.equal(f.startup.client.state().persistent,false);
});
test('экспорт новых фаз содержит только числа, без URL, ника, ключа и приглашения',async()=>{
 const f=fixture();await f.startup.start();f.startup.attach(()=>{});const text=f.diag.exportText();
 for(const secret of [f.key,'PRIVATE','private.example','SECRET','script.google'])assert.equal(text.includes(secret),false);
 for(const row of JSON.parse(text).rows)for(const value of Object.values(row))assert.equal(typeof value,'number');
});
test('неизвестные browser timing не превращаются в нулевое время Google',()=>{
 const empty=plain(startupApi.navigationNumbers({startTime:0,responseEnd:0,responseStart:0,requestStart:0,domContentLoadedEventEnd:0}));
 assert.ok(Object.values(empty).every(v=>v===-1));assert.ok(Object.values(plain(startupApi.navigationNumbers(null))).every(v=>v===-1));
});
test('диагностические режимы меняют только разрешённые флаги, секрет не участвует в режиме',()=>{
 for(const [hash,mode]of [['',0],['#nowake&lateentry',0],['#diag',1],['#diag&nowake',3],['#diag&lateentry',5],['#key=SECRET&diag&nowake&lateentry',7]])assert.equal(diagApi.mode(hash),mode);
});

test('размеры документа — только числовые байты, нули сохраняются без вывода о кэше',()=>{
 const base={startTime:0,responseEnd:20,responseStart:10,requestStart:5};
 const numbers=plain(startupApi.navigationNumbers({...base,transferSize:500,encodedBodySize:200,decodedBodySize:900,name:'SECRET'}));
 assert.equal(numbers.documentTransferBytes,500);assert.equal(numbers.documentEncodedBytes,200);assert.equal(numbers.documentDecodedBytes,900);
 assert.equal(numbers.name,undefined);
 const zero=plain(startupApi.navigationNumbers({...base,transferSize:0,encodedBodySize:0,decodedBodySize:0}));
 assert.equal(zero.documentTransferBytes,0);
 const unknown=plain(startupApi.navigationNumbers({...base,transferSize:'secret',encodedBodySize:NaN,decodedBodySize:-2}));
 assert.equal(unknown.documentTransferBytes,-1);assert.equal(unknown.documentEncodedBytes,-1);assert.equal(unknown.documentDecodedBytes,-1);
});

test('view anchors compose with diagnostic flags without exporting keys or invitations',()=>{
 assert.equal(diagApi.anchor('#diag&calendar-month&nowake'),'calendar-month');
 assert.equal(diagApi.anchor('#map-title&diag'),'map-title');
 assert.equal(diagApi.anchor('#key=SECRET&diag'),'');
 assert.equal(diagApi.withAnchor('#diag&nowake&diag&join=SECRET','about'),'#about&diag&nowake');
 assert.equal(diagApi.mode(diagApi.withAnchor('#diag&nowake&lateentry','about')),7);
 assert.equal(diagApi.withAnchor('#nowake&key=SECRET','about'),'#about');
});
