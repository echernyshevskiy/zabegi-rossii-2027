const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
const {test}=require('node:test');
const {harness}=require('./team-harness.cjs');
const context=vm.createContext({URL,AbortController,setTimeout,clearTimeout,crypto:require('node:crypto')});
for (const file of ['team_diagnostics.js','team_activity.js']) vm.runInContext(fs.readFileSync(path.join(__dirname,'../../work',file),'utf8'),context);
const diag=vm.runInContext('TeamDiagnostics',context),api=vm.runInContext('TeamRead',context);
const plain=value=>JSON.parse(JSON.stringify(value));
const mark={raceId:900001,kind:'хочу',distanceId:null,state:'поставить'};
function fixture() {
  const values=new Map();let time=1200,fail=false,corrupt=false,hold=null;
  const storage={getItem:k=>values.get(k)||null,setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)};
  const server=harness(),key=server.add(1,'СЕКРЕТНЫЙ НИК');
  const diagnostic=diag.create({storage,device:'Android',clock:()=>time});
  const location={hash:'#key='+key+'&diag',pathname:'/',search:''};
  const client=api.create({endpoint:'https://script.google.com/macros/s/test/exec',storage,location,
    history:{replaceState(state,title,url){location.hash=url.includes('#')?'#'+url.split('#')[1]:'';}},
    diagnostics:diagnostic,fetch:async(url,init)=>{
      if(hold) await hold;
      time+=200;
      if(fail) throw Error(key+'СЕКРЕТНЫЙ НИК');
      const data=init.method==='GET'?server.read(key):server.post(JSON.parse(init.body));
      data.timing={serverMs:80,lockWaitMs:4,steps:{people:10,marks:20,journal:8,persist:25,secret:key},nick:'СЕКРЕТНЫЙ НИК'};
      if(corrupt&&data.receipt) data.receipt.requestId='wrong';
      return {ok:true,json:async()=>data};
    }});
  return {values,storage,client,diagnostic,server,key,location,get time(){return time;},set time(v){time=v;},
    set fail(v){fail=v;},set corrupt(v){corrupt=v;},set hold(v){hold=v;}};
}

test('diag — отдельный флаг; совместим с личной ссылкой и не активируется от части ключа',async()=>{
  for(const value of ['#diag','#key=abc&diag','#diag?key=abc']) assert.equal(diag.enabled(value),true);
  for(const value of ['','#diagnostic','#key=diag','#notdiag']) assert.equal(diag.enabled(value),false);
  const h=fixture();await h.client.refresh({source:'navigation'});
  assert.equal(h.location.hash,'#diag');assert.equal(h.client.state().me.nick,'СЕКРЕТНЫЙ НИК');
  assert.equal(plain(h.diagnostic.state()).rows.length,1);
});

test('вход включает загрузку страницы, запись — ожидание свежего ответа и частей timing',async()=>{
  const h=fixture();await h.client.refresh({source:'navigation'});
  assert.equal(h.diagnostic.state().rows[0].ms,1400);
  let release;h.hold=new Promise(resolve=>release=resolve);
  const pending=h.client.write(mark);assert.equal(h.diagnostic.state().rows.length,1);
  h.time+=500;release();await pending;
  const row=plain(h.diagnostic.state()).rows[1];
  assert.deepEqual({action:row.action,kind:row.kind,result:row.result,ms:row.ms,serverMs:row.serverMs,lockWaitMs:row.lockWaitMs,persist:row.persist},
    {action:2,kind:1,result:1,ms:700,serverMs:80,lockWaitMs:4,persist:25});
  h.hold=null;await h.client.write({...mark,state:'снять'});
  assert.equal(h.diagnostic.state().rows[2].action,3);
  await h.client.write({...mark,kind:'купил',distanceId:11});
  assert.equal(h.diagnostic.state().rows[3].kind,2);
});

test('ошибка сети и неверная квитанция не становятся успешным замером; повтор отдельный',async()=>{
  const h=fixture();await h.client.refresh({source:'navigation'});h.fail=true;
  await h.client.write(mark);assert.equal(h.diagnostic.state().rows[1].result,0);
  assert.equal(h.diagnostic.state().rows[1].serverMs,-1);
  h.fail=false;h.corrupt=true;await h.client.write(mark,{retry:true});
  assert.equal(h.diagnostic.state().rows[2].result,0);
  h.corrupt=false;await h.client.write(mark,{retry:true});
  assert.equal(h.diagnostic.state().rows[3].result,1);
  assert.equal(h.server.sheets.get('Журнал').getLastRow(),2);
});

test('фоновое чтение не считается входом, повторная загрузка ждёт сервер даже с локальным ником',async()=>{
  const h=fixture();await h.client.refresh({source:'navigation'});await h.client.refresh();
  assert.equal(h.diagnostic.state().rows.length,1);
  await h.client.refresh({source:'navigation'});assert.equal(h.diagnostic.state().rows.length,2);
  h.fail=true;await h.client.refresh({source:'navigation'});
  assert.equal(h.diagnostic.state().rows[2].result,0);
});

test('прерванный выходом запрос сохраняется как прерванный; гостевой вход не считается личным',async()=>{
  const h=fixture();await h.client.refresh({source:'navigation'});
  let release;h.hold=new Promise(resolve=>release=resolve);
  const writing=h.client.write(mark);const leaving=h.client.logout();release();await Promise.all([writing,leaving]);
  assert.equal(h.diagnostic.state().rows[1].result,2);
  await h.client.refresh({source:'navigation'});assert.equal(h.diagnostic.state().rows.length,2);
});

test('копирование и сохранение — только числовой белый список и тип устройства',async()=>{
  const h=fixture();await h.client.refresh({source:'navigation'});await h.client.write(mark);
  const text=h.diagnostic.exportText(),saved=h.values.get(diag.storageKey);
  for(const content of [text,saved]) {
    assert.equal(content.includes(h.key),false);assert.equal(content.includes('СЕКРЕТНЫЙ НИК'),false);
    assert.equal(content.includes('script.google'),false);assert.equal(content.includes('secret'),false);
  }
  const report=JSON.parse(text);assert.equal(report.device,'Android');
  for(const row of report.rows) for(const value of Object.values(row)) assert.equal(typeof value,'number');
  h.diagnostic.setCold(0,true);h.diagnostic.setStage(1);
  await h.client.write({...mark,state:'снять'});
  const restored=diag.create({storage:h.storage,device:'Android'}).state();
  assert.equal(restored.rows[0].cold,1);assert.equal(restored.stage,1);assert.equal(restored.rows[2].stage,1);
  h.diagnostic.clear();assert.equal(h.diagnostic.state().rows.length,0);
});

test('неизвестные/вредоносные поля timing и сохранённого отчёта отбрасываются',()=>{
  const store=new Map();const storage={getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,v)};
  const d=diag.create({storage,device:'secret',clock:()=>10});
  const t=d.begin({action:1});d.finish(t,{result:1,timing:{serverMs:'secret',lockWaitMs:Infinity,steps:{persist:-2,people:12,unknown:'secret'}}});
  d.finish(t,{result:1});assert.equal(d.state().rows.length,1);
  const report=JSON.parse(d.exportText());assert.equal(report.device,'Desktop');
  assert.equal(report.rows[0].serverMs,-1);assert.equal(report.rows[0].lockWaitMs,-1);assert.equal(report.rows[0].persist,-1);
  const polluted=JSON.parse(store.get(diag.storageKey));polluted.rows[0].key='secret';polluted.rows.push({ms:'secret'});
  store.set(diag.storageKey,JSON.stringify(polluted));
  const restored=diag.create({storage,device:'Android'});assert.equal(restored.state().rows.length,1);
  assert.equal(restored.exportText().includes('secret'),false);
});

test('без timing — явные -1; запрет хранилища и сбой панели не ломают измерение',()=>{
  const d=diag.create({device:'Android',storage:{getItem(){throw Error();},setItem(){throw Error();}},clock:()=>42,onChange(){throw Error();}});
  const t=d.begin({action:2,kind:1});assert.doesNotThrow(()=>d.finish(t,{result:1}));
  const state=d.state();assert.equal(state.persistent,false);assert.equal(state.rows[0].serverMs,-1);
  assert.equal(state.rows[0].ms,0);assert.equal(JSON.parse(d.exportText()).rows.length,1);
});

test('история ограничена 200 строками; изменение серии не переименовывает текущий запрос',()=>{
  const d=diag.create({storage:{getItem(){return null;},setItem(){}},device:'Android',clock:()=>10});
  const first=d.begin({action:1});d.setStage(1);d.finish(first,{result:1});
  assert.equal(d.state().rows[0].stage,0);
  for(let i=0;i<201;i++) d.finish(d.begin({action:2,kind:1}),{result:1});
  assert.equal(d.state().rows.length,200);assert.ok(d.state().rows.every(row=>row.stage===1));
});

test('тип устройства укрупнён, полный User-Agent не экспортируется',()=>{
  for(const [userAgent,maxTouchPoints,result] of [['Android 99 Model Secret',1,'Android'],['iPhone secret',1,'iPhone'],['iPad',1,'iPad'],['Macintosh',5,'iPad'],['Windows Secret',0,'Desktop']])
    assert.equal(diag.deviceType({userAgent,maxTouchPoints}),result);
});
