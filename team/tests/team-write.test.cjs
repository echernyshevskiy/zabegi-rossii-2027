const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),crypto=require('node:crypto');
const assert=require('node:assert/strict');
const {test}=require('node:test');
const {harness}=require('./team-harness.cjs');
const root=path.join(__dirname,'../..');
const context=vm.createContext({URL,AbortController,setTimeout,clearTimeout,crypto});
for (const file of ['team_activity.js','team_transfer.js']) vm.runInContext(fs.readFileSync(path.join(root,'work',file),'utf8'),context);
const api=vm.runInContext('TeamRead',context),transfer=vm.runInContext('TeamTransfer',context);
const plain=v=>JSON.parse(JSON.stringify(v));
const mark={raceId:900001,kind:'хочу',distanceId:null,state:'поставить'};
function fixture(options={}) {
  const server=options.server||harness(),key=options.key||server.add(1),calls=[],storage=new Map();
  const store={getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)};
  let reject=false,delay=null,corrupt=false;
  const client=api.create({endpoint:'https://script.google.com/macros/s/test/exec',storage:store,
    location:{hash:'#key='+key,pathname:'/',search:''},history:{replaceState(){}},...options,
    fetch:async(url,init)=>{
      calls.push({url,init});
      const data=init.method==='POST'?server.post(JSON.parse(init.body)):server.read(new URL(url).searchParams.get('key'));
      if(init.method==='POST') {
        if(delay) await delay;
        if(reject) throw Error('network-secret');
        if(corrupt) data.receipt.requestId='wrong';
      }
      return {ok:true,json:async()=>data};
    }});
  return {client,server,key,calls,storage,store,set reject(v){reject=v;},set delay(v){delay=v;},set corrupt(v){corrupt=v;}};
}
test('POST simple request: желаемое состояние, UUID и ключ только в теле, подтверждённый own',async()=>{
  const h=fixture();await h.client.refresh();assert.equal(await h.client.write(mark),true);
  const call=h.calls.filter(c=>c.init.method==='POST').at(-1),body=JSON.parse(call.init.body);
  assert.equal(call.init.method,'POST');assert.equal(call.init.headers['Content-Type'],'text/plain;charset=UTF-8');
  assert.equal(call.init.credentials,'omit');assert.equal(call.url.includes(h.key),false);
  assert.equal(body.key,h.key);assert.equal(body.state,'поставить');assert.equal(body.participantId,undefined);
  assert.match(body.requestId,/^[\da-f-]{36}$/);assert.equal(h.client.state().own.length,1);
  assert.equal(JSON.stringify(h.client.state()).includes(h.key),false);
});

test('личная и гостевая копии обновляются только после подтверждённой записи',async()=>{
  const h=fixture();await h.client.refresh();
  let finish;h.delay=new Promise(r=>finish=r);
  const pending=h.client.write(mark);
  assert.equal(JSON.parse(h.storage.get(api.privateCacheName)).data.own.length,0);
  finish();await pending;
  const privateCopy=JSON.parse(h.storage.get(api.privateCacheName));
  assert.equal(privateCopy.data.own.length,1);
  assert.equal(privateCopy.data.races[900001].want.count,1);
  const publicCopy=JSON.parse(h.storage.get(api.publicCacheName));
  assert.equal(publicCopy.data.races[900001].want.count,1);
  assert.equal(JSON.stringify(publicCopy).includes('nick'),false);
  h.reject=true;await h.client.write({...mark,state:'снять'});
  assert.equal(JSON.parse(h.storage.get(api.privateCacheName)).data.own.length,1);
});
test('оптимистичная отметка: одинаковые быстрые команды объединяются; фоновое чтение не мешает записи',async()=>{
  const h=fixture();await h.client.refresh();let resolve;h.delay=new Promise(r=>resolve=r);
  const pending=h.client.write(mark);assert.equal(h.client.state().writing,true);assert.equal(h.client.state().own.length,1);
  const duplicate=h.client.write(mark);await Promise.resolve();await h.client.refresh();assert.equal(h.calls.filter(c=>c.init.method==='POST').length,1);
  resolve();assert.equal(await pending,true);assert.equal(await duplicate,true);assert.equal(h.client.state().writing,false);
});

test('потерянный ответ после записи: rollback, ручной повтор того же тела, без второй строки',async()=>{
  const h=fixture();await h.client.refresh();h.reject=true;
  assert.equal(await h.client.write(mark),false);assert.equal(h.client.state().own.length,0);
  assert.equal(h.server.read(h.key).own.length,1);assert.equal(h.client.state().operations[0].status,'error');
  const body=h.calls.at(-1).init.body;assert.equal(await h.client.write({...mark,state:'снять'}),false);
  h.reject=false;assert.equal(await h.client.write(mark,{retry:true}),true);
  assert.equal(h.calls.filter(c=>c.init.method==='POST').at(-1).init.body,body);assert.equal(h.server.sheets.get('Журнал').getLastRow(),2);
  assert.equal(h.client.state().own.length,1);assert.equal(h.client.state().operations.length,0);
});
test('тайм-аут отменяет запрос; нет автоматического повтора',async()=>{
  let timeout;
  const h=fixture({setTimer:fn=>{timeout=fn;return 1;},clearTimer(){}});await h.client.refresh();
  // Отдельный транспорт, действительно учитывающий AbortSignal.
  const key=h.key,client=api.create({endpoint:'https://script.google.com/macros/s/test/exec',storage:h.store,
    location:{hash:'#key='+key,pathname:'/',search:''},history:{replaceState(){}},setTimer:fn=>{timeout=fn;return 1;},clearTimer(){},
    fetch:async(url,init)=>init.method==='GET'?{ok:true,json:async()=>h.server.read(key)}:
      new Promise((resolve,reject)=>init.signal.addEventListener('abort',()=>reject(Error('aborted'))))});
  await client.refresh();const pending=client.write(mark);await Promise.resolve();timeout();assert.equal(await pending,false);
  assert.equal(client.state().operations[0].status,'error');assert.equal(client.state().own.length,0);
});
test('отключение участника при POST очищает личность и не записывает отметку',async()=>{
  const h=fixture();await h.client.refresh();h.server.sheets.get('Участники').getRange(2,4).setValue('нет');
  assert.equal(await h.client.write(mark),false);assert.equal(h.client.state().hasKey,false);
  assert.equal(h.client.state().own.length,0);assert.equal(h.client.state().me,null);
});
test('запоздалый POST после выхода не возвращает собственные отметки или ники',async()=>{
  const h=fixture();await h.client.refresh();let resolve;h.delay=new Promise(r=>resolve=r);
  const pending=h.client.write(mark);await h.client.logout();resolve();assert.equal(await pending,false);
  assert.equal(h.client.state().me,null);assert.equal(h.client.state().own.length,0);assert.equal(h.client.state().hasKey,false);
});
test('несовпадающая квитанция не подтверждает сохранение',async()=>{
  const h=fixture();await h.client.refresh();h.corrupt=true;assert.equal(await h.client.write(mark),false);
  assert.equal(h.client.state().own.length,0);assert.equal(h.client.state().operations[0].status,'error');
});
test('два клиента: покупки только автора; другой участник видит после обновления',async()=>{
  const server=harness(),a=fixture({server,key:server.add(1,'А')}),b=fixture({server,key:server.add(2,'Б')});
  await a.client.refresh();await b.client.refresh();
  await a.client.write(mark);await a.client.write({...mark,kind:'купил',distanceId:11});await a.client.write({...mark,kind:'купил',distanceId:12});
  await b.client.write(mark);await b.client.refresh();
  const data=b.client.state();assert.equal(data.own.length,1);assert.equal(data.snapshot.races[900001].want.count,1);
  assert.equal(data.snapshot.races[900001].run.count,1);assert.equal(data.snapshot.races[900001].run.members[0].nick,'А');
  await b.client.write({...mark,state:'снять'});assert.equal(server.read(a.key).own.length,3);
});
test('без ключа или без настроек POST отсутствует',async()=>{
  const h=fixture();await h.client.logout();const count=h.calls.length;
  assert.equal(await h.client.write(mark),false);assert.equal(h.calls.length,count);
  const disabled=api.create({endpoint:null});assert.equal(await disabled.write(mark),false);
});
const races=[{id:900001,name:'Тестовый забег',detail:{slots:[{id:11},{id:12}]}}];
const local=()=>new Map([['900001',{want:true,bought:new Set(['distance:11','distance:12','unknown']),previous:[]}]]);
test('перенос не начинается сам; отказ запоминается отдельно для участника',async()=>{
  const h=fixture();await h.client.refresh();const records=local(),count=h.calls.length;
  const t=transfer.create({storage:h.store,memberId:1,records,races,client:h.client});assert.equal(h.calls.length,count);
  t.dismiss();await t.run();assert.equal(h.calls.length,count);assert.equal(records.size,1);
  const again=transfer.create({storage:h.store,memberId:1,records,races,client:h.client});assert.equal(again.state().decision,'declined');
  const other=transfer.create({storage:h.store,memberId:2,records,races,client:h.client});assert.equal(other.state().decision,'');
});
test('перенос удаляет только подтверждённые локальные отметки; неизвестная дистанция остаётся',async()=>{
  const h=fixture();await h.client.refresh();const records=local();let persisted=0;
  const t=transfer.create({storage:h.store,memberId:1,records,races,client:h.client,persist:()=>{persisted++;return true;}});
  await t.run();assert.equal(t.state().decision,'done');assert.equal(persisted,3);
  assert.equal(records.get('900001').want,false);assert.deepEqual([...records.get('900001').bought],['unknown']);
  assert.equal(h.server.read(h.key).own.length,3);assert.equal(t.state().unknown.length,1);
});
test('перенос останавливается после ошибки; продолжение только вручную и с тем же UUID',async()=>{
  const h=fixture();await h.client.refresh();const records=local();h.reject=true;
  const t=transfer.create({storage:h.store,memberId:1,records,races,client:h.client});await t.run();
  assert.equal(t.state().index,0);assert.equal(records.get('900001').want,true);assert.equal(h.calls.length,2);
  const body=h.calls.at(-1).init.body;h.reject=false;await t.run();
  assert.equal(h.calls[2].init.body,body);assert.equal(t.state().decision,'done');
  assert.equal(h.server.sheets.get('Журнал').getLastRow(),4);
});
test('выход во время переноса прекращает пакет и сохраняет локальную отметку',async()=>{
  const h=fixture();await h.client.refresh();let resolve;h.delay=new Promise(r=>resolve=r);const records=local();
  const t=transfer.create({storage:h.store,memberId:1,records,races,client:h.client});const pending=t.run();
  await Promise.resolve();t.cancel();await h.client.logout();resolve();await pending;
  assert.equal(t.state().index,0);assert.equal(records.get('900001').want,true);assert.equal(h.calls.filter(c=>c.init.method==='POST').length,1);
});
test('плохие собственные отметки отклоняются до показа/записи',()=>{
  const h=harness(),key=h.add(1),data=h.read(key);
  data.own=[{raceId:900001,kind:'купил',distanceId:-1}];assert.throws(()=>api.normalize(data,true));
});
test('перенос не принимает повтор неудавшегося снятия за подтверждение постановки',async()=>{
  const h=fixture();await h.client.refresh();await h.client.write(mark);h.reject=true;
  await h.client.write({...mark,state:'снять'});const removal=h.calls.at(-1).init.body;
  const records=new Map([['900001',{want:true,bought:new Set(),previous:[]}]]);
  const t=transfer.create({storage:h.store,memberId:1,records,races,client:h.client});h.reject=false;await t.run();
  assert.equal(t.state().decision,'done');assert.equal(records.size,0);assert.equal(h.server.read(h.key).own.length,1);
  const posts=h.calls.filter(c=>c.init.method==='POST');
  assert.equal(posts.at(-2).init.body,removal);assert.equal(JSON.parse(posts.at(-1).init.body).state,'поставить');
  assert.notEqual(JSON.parse(removal).requestId,JSON.parse(posts.at(-1).init.body).requestId);
});
test('старый повтор постановки после нового снятия не удаляет локальную копию при переносе',async()=>{
  const h=fixture();await h.client.refresh();h.reject=true;await h.client.write(mark);
  h.server.post(h.server.make(h.key,{state:'снять'}));h.reject=false;
  const records=new Map([['900001',{want:true,bought:new Set(),previous:[]}]]);
  const t=transfer.create({storage:h.store,memberId:1,records,races,client:h.client});await t.run();
  assert.equal(t.state().decision,'');assert.equal(records.get('900001').want,true);assert.equal(h.server.read(h.key).own.length,0);
  await t.run();assert.equal(t.state().decision,'done');assert.equal(records.size,0);assert.equal(h.server.read(h.key).own.length,1);
});

test('понятный предел 150 на странице: откат, удаление другой отметки и явный повтор',async()=>{
  const h=fixture();h.server.ctx.enableTeamFastStore();h.server.props.TEAM_MODE='live';
  h.server.props.TEAM_FAST_P_1=h.server.ctx.TeamFastCodec.encode({rev:1,archive:1,marks:Array.from({length:150},(_,i)=>({raceId:i+1,participantId:1,kind:'хочу',distanceId:null,updatedAt:h.server.state.now})),logs:[]});
  await h.client.refresh();assert.equal(await h.client.write(mark),false);
  assert.equal(h.client.state().own.length,150);assert.match(h.client.state().operations[0].message,/150/);
  assert.equal(await h.client.write({...mark,raceId:1,state:'снять'}),true);
  assert.equal(await h.client.write(mark,{retry:true}),true);assert.equal(h.client.state().own.length,150);
});
