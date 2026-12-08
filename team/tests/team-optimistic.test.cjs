const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),crypto=require('node:crypto');
const assert=require('node:assert/strict');const {test}=require('node:test');
const {harness}=require('./team-harness.cjs');
const context=vm.createContext({URL,AbortController,setTimeout,clearTimeout,crypto});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../../work/team_activity.js'),'utf8')+'\nglobalThis.api=TeamRead;',context);
const api=context.api,plain=v=>JSON.parse(JSON.stringify(v));
const want={raceId:900001,kind:'хочу',distanceId:null,state:'поставить'};
const buy={...want,kind:'купил',distanceId:11};
const tick=()=>new Promise(resolve=>setImmediate(resolve));
function fixture({initial,server:h=harness(),key=h.add(1,'А'),timers={},replyPost}={}) {
  const values=new Map(initial||[]),posts=[],reads=[],states=[];let delayPosts=false,delayReads=false,failReads=false;
  const storage={getItem:k=>values.get(k)||null,setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)};
  const client=api.create({endpoint:'https://script.google.com/macros/s/test/exec',storage,
    location:{hash:'#key='+key,pathname:'/',search:''},history:{replaceState(){}},onChange:s=>states.push(s),...timers,
    fetch:async(url,init)=>{
      const writing=init.method==='POST';const body=writing?JSON.parse(init.body):null;
      const packet={body,init,reply:writing?(replyPost?replyPost(body,h):h.post(body)):h.read(new URL(url).searchParams.get('key'))};
      (writing?posts:reads).push(packet);
      if(writing?delayPosts:delayReads) await new Promise((resolve,reject)=>{packet.release=resolve;packet.reject=reject;init.signal.addEventListener('abort',()=>reject(Error('abort')),{once:true});});
      if(!writing&&failReads) throw Error('offline');
      return {ok:true,json:async()=>packet.reply};
    }});
  return {client,h,key,values,posts,reads,states,storage,set delayPosts(v){delayPosts=v;},set delayReads(v){delayReads=v;},set failReads(v){failReads=v;}};
}
function toggle(h,mark=want) {
  const selected=h.client.state().own.some(m=>m.raceId===mark.raceId&&m.kind===mark.kind&&m.distanceId===mark.distanceId);
  return h.client.write({...mark,state:selected?'снять':'поставить'});
}

test('сразу меняются отметка, количества и ники; неподтверждённое не сохраняется в кэш',async()=>{
  const f=fixture();await f.client.refresh();f.delayPosts=true;
  const p=toggle(f);let s=f.client.state();assert.equal(s.own.length,1);assert.equal(s.snapshot.races[900001].want.count,1);
  assert.equal(s.snapshot.races[900001].want.members[0].nick,'А');assert.equal(s.writing,true);
  assert.equal(JSON.parse(f.values.get(api.privateCacheName)).data.own.length,0);
  await tick();f.posts[0].release();await p;await tick();
  assert.equal(f.client.state().writing,false);assert.equal(JSON.parse(f.values.get(api.privateCacheName)).data.own.length,1);
});

test('пять быстрых переключений объединяются в одну последнюю команду',async()=>{
  const f=fixture();await f.client.refresh();const promises=[];
  for(let i=0;i<5;i++) promises.push(toggle(f));
  await Promise.all(promises);await tick();assert.equal(f.posts.length,1);
  assert.equal(f.posts[0].body.state,'поставить');assert.equal(f.h.read(f.key).own.length,1);
  assert.equal(f.h.sheets.get('Журнал').getLastRow(),2);
});

test('во время записи хранится только последнее желание; порядок одной отметки сохраняется',async()=>{
  const f=fixture();await f.client.refresh();f.delayPosts=true;
  const promises=[toggle(f)];await tick();
  for(let i=0;i<5;i++) promises.push(toggle(f));
  assert.equal(f.posts.length,1);assert.equal(f.client.state().own.length,0);
  f.posts[0].release();await tick();assert.equal(f.posts.length,2);assert.equal(f.posts[1].body.state,'снять');
  assert.notEqual(f.posts[0].body.requestId,f.posts[1].body.requestId);
  f.posts[1].release();await Promise.all(promises);await tick();assert.equal(f.h.read(f.key).own.length,0);
});

test('разные отметки отправляются независимо; запоздалый снимок не стирает уже подтверждённую',async()=>{
  const f=fixture();await f.client.refresh();f.delayPosts=true;
  const a=toggle(f),b=toggle(f,buy);await tick();assert.equal(f.posts.length,2);
  let s=f.client.state();assert.equal(s.own.length,2);assert.equal(s.snapshot.races[900001].want.count,0);
  assert.equal(s.snapshot.races[900001].run.count,1);assert.equal(s.snapshot.races[900001].distances[11].count,1);
  f.posts[1].release();await b;
  assert.equal(f.client.state().own.length,2);assert.equal(f.client.state().snapshot.races[900001].run.count,1);
  f.posts[0].release();await a;await tick();
  s=f.client.state();assert.equal(s.own.length,2);assert.equal(s.snapshot.races[900001].run.count,1);
  assert.equal(s.snapshot.races[900001].want.count,0);
});

test('ошибка откатывает отметку и связанные счётчики; фон не повторяет запись; ручной повтор с тем же UUID',async()=>{
  const f=fixture();await f.client.refresh();await toggle(f);await tick();f.delayPosts=true;
  const p=toggle(f,buy);assert.equal(f.client.state().snapshot.races[900001].want.count,0);
  await tick();f.posts[1].reject(Error('network'));assert.equal(await p,false);
  let s=f.client.state();assert.equal(s.snapshot.races[900001].want.count,1);assert.equal(s.snapshot.races[900001].run.count,0);
  assert.equal(s.operations[0].status,'error');assert.equal(s.writing,false);
  const count=f.posts.length;await f.client.refresh();await tick();assert.equal(f.posts.length,count);
  f.delayPosts=false;assert.equal(await f.client.write(buy,{retry:true}),true);await tick();
  assert.equal(f.posts[1].init.body,f.posts[2].init.body);assert.equal(f.client.state().snapshot.races[900001].run.count,1);
});

test('нажатие во время первого входа видно сразу, но POST ждёт свежего подтверждения',async()=>{
  const f=fixture();f.delayReads=true;const login=f.client.refresh();
  const p=toggle(f);assert.equal(f.client.state().own.length,1);assert.equal(f.client.state().memberId,null);
  await tick();assert.equal(f.posts.length,0);f.delayReads=false;f.reads[0].release();
  await login;assert.equal(await p,true);await tick();assert.equal(f.posts.length,1);assert.equal(f.h.read(f.key).own.length,1);
});

test('ошибка входа возвращает раннюю отметку с сообщением; восстановление чтения само её не отправляет',async()=>{
  const f=fixture();f.delayReads=true;f.failReads=true;const login=f.client.refresh();const p=toggle(f);
  f.reads[0].release();await login;assert.equal(await p,false);
  let s=f.client.state();assert.equal(s.own.length,0);assert.equal(s.operations[0].status,'error');assert.match(s.operations[0].message,/Не удалось сохранить/);
  assert.equal(f.posts.length,0);f.failReads=false;f.delayReads=false;await f.client.refresh();await tick();
  assert.equal(f.posts.length,0);assert.equal(await f.client.write(want,{retry:true}),true);await tick();assert.equal(f.posts.length,1);
});

test('нажатие до входа не теряет состояние при наличии локальной копии; запросы не переживают перезагрузку',async()=>{
  const first=fixture();await first.client.refresh();await toggle(first);await tick();
  const f=fixture({initial:first.values,server:first.h,key:first.key});f.delayReads=true;const login=f.client.refresh();
  const p=toggle(f);assert.equal(f.client.state().own.length,0);await tick();assert.equal(f.posts.length,0);
  const reloaded=fixture({initial:f.values,server:f.h,key:f.key});assert.equal(reloaded.client.state().operations.length,0);
  assert.equal(reloaded.client.state().own.length,1);
  f.delayReads=false;f.reads[0].release();await login;assert.equal(await p,true);await tick();assert.equal(f.h.read(f.key).own.length,0);
});

test('отключение доступа при параллельных запросах очищает ники и желания, поздний ответ их не возвращает',async()=>{
  const f=fixture();await f.client.refresh();f.delayPosts=true;const a=toggle(f);await tick();
  f.h.sheets.get('Участники').getRange(2,4).setValue('нет');const b=toggle(f,buy);await tick();
  f.posts[1].release();assert.equal(await b,false);assert.equal(await a,false);
  f.posts[0].release();await tick();assert.equal(f.client.state().hasKey,false);assert.equal(f.client.state().own.length,0);
  assert.equal(f.client.state().me,null);
});

test('после завершения запросов свежая сверка учитывает изменение с другого устройства',async()=>{
  const f=fixture();await f.client.refresh();f.delayPosts=true;const a=toggle(f);await tick();
  f.h.post(f.h.make(f.key,{state:'снять'}));f.posts[0].release();await a;await tick();
  assert.equal(f.h.read(f.key).own.length,0);assert.equal(f.client.state().own.length,0);
});

test('неуспех последней команды после успешной первой откатывает к первому подтверждению',async()=>{
  const f=fixture();await f.client.refresh();f.delayPosts=true;
  const a=toggle(f);await tick();const b=toggle(f);f.posts[0].release();await tick();
  f.posts[1].reject(Error('offline'));assert.equal(await a,false);assert.equal(await b,false);
  assert.equal(f.client.state().own.length,1);assert.equal(f.client.state().snapshot.races[900001].want.count,1);
  f.delayPosts=false;await f.client.write({...want,state:'снять'},{retry:true});await tick();assert.equal(f.client.state().own.length,0);
  assert.equal(f.posts[1].body.requestId,f.posts[2].body.requestId);
});

test('ошибка сверки после подтверждения не отменяет сохранённую отметку и требует явного повторения чтения',async()=>{
  const f=fixture();await f.client.refresh();f.delayPosts=true;const p=toggle(f);await tick();
  f.failReads=true;f.posts[0].release();assert.equal(await p,true);await tick();
  const s=f.client.state();assert.equal(s.own.length,1);assert.equal(s.phase,'ready');assert.match(s.syncError,/сверить/);
  assert.equal(s.operations.length,0);f.failReads=false;await f.client.refresh();assert.equal(f.client.state().syncError,'');
});

test('после потери ответа ручной повтор сначала восстанавливает прежний UUID, затем последнее изменённое желание',async()=>{
  const f=fixture();await f.client.refresh();f.delayPosts=true;const a=toggle(f);await tick();const b=toggle(f);
  f.posts[0].reject(Error('lost'));assert.equal(await a,false);assert.equal(await b,false);
  assert.equal(f.client.state().own.length,0);f.delayPosts=false;
  assert.equal(await f.client.write({...want,state:'снять'},{retry:true}),true);await tick();
  assert.equal(f.posts.length,3);assert.equal(f.posts[0].init.body,f.posts[1].init.body);
  assert.equal(f.posts[2].body.state,'снять');assert.notEqual(f.posts[2].body.requestId,f.posts[0].body.requestId);
  assert.equal(f.h.read(f.key).own.length,0);assert.equal(f.client.state().own.length,0);
});


// Ответ busy означает явный отказ сервера, а не неизвестный исход сетевого обрыва.
function controlledTimers() {
  const callbacks=new Map();let next=0;
  return {setTimer(fn,ms){const id=++next;callbacks.set(id,{fn,ms});return id;},
    clearTimer(id){callbacks.delete(id);},
    fire(maxMs=19999){for(const [id,item] of [...callbacks]) if(item.ms<=maxMs){callbacks.delete(id);item.fn();}},
    get count(){return callbacks.size;}};
}
function busyBurst({always=false}={}) {
  const timers=controlledTimers(),attempts=new Map();
  const f=fixture({timers,replyPost(body,h){
    const n=(attempts.get(body.requestId)||0)+1;attempts.set(body.requestId,n);
    // Первый проходит, два получают отказ busy по одному разу, четвёртый — два раза.
    const position=[...attempts.keys()].indexOf(body.requestId);
    h.state.busy=always||n<=Math.min(position,2);
    const reply=h.post(body);h.state.busy=false;return reply;
  }});
  f.h.ctx.teamTestCatalog_=()=>({version:1,races:[0,1,2,3].map(i=>({id:900001+i,name:'Тест '+i,distances:[]}))});
  return {...f,timers,attempts};
}

for(const mode of ['sheet','fast']) test('четыре быстрых сердечка в '+mode+': busy повторяется ограниченно, отметки и журнал без дублей',async()=>{
  const f=busyBurst();if(mode==='fast') f.h.ctx.enableTeamFastStore();await f.client.refresh();
  const actions=[0,1,2,3].map(i=>toggle(f,{...want,raceId:900001+i}));await tick();
  assert.equal(f.posts.length,4);assert.equal(f.client.state().own.length,4);
  assert.equal(f.client.state().operations.filter(op=>op.status==='error').length,0);
  assert.match(f.client.state().operations[0].message,/занято/);
  f.timers.fire();await tick();f.timers.fire();await tick();
  assert.deepEqual(await Promise.all(actions),[true,true,true,true]);await tick();
  assert.equal(f.h.read(f.key).own.length,4);if(mode==='fast')f.h.ctx.syncTeamFastStore();
  assert.equal(f.h.sheets.get('Журнал').getLastRow(),5);
  for(const id of f.attempts.keys()){
    const packets=f.posts.filter(p=>p.body.requestId===id);
    assert.equal(new Set(packets.map(p=>p.init.body)).size,1);
  }
  assert.equal(f.client.state().operations.length,0);assert.equal(f.timers.count,0);
});

test('постоянный busy: только два автоматических повтора, затем явная ошибка и ручной повтор с тем же UUID',async()=>{
  const f=busyBurst({always:true});await f.client.refresh();const action=toggle(f);await tick();
  f.timers.fire();await tick();f.timers.fire();await tick();
  assert.equal(await action,false);assert.equal(f.posts.length,3);
  assert.equal(f.client.state().own.length,0);assert.match(f.client.state().operations[0].message,/занято/);
  const body=f.posts[0].init.body;await f.client.refresh();await tick();f.timers.fire();await tick();
  assert.equal(f.posts.length,3);
  const retry=f.client.write(want,{retry:true});await tick();f.timers.fire();await tick();f.timers.fire();await tick();
  assert.equal(await retry,false);assert.equal(f.posts.length,6);assert.ok(f.posts.every(p=>p.init.body===body));
  assert.equal(f.timers.count,0);
});

test('выход во время задержки busy отменяет таймер и дальнейшую отправку',async()=>{
  const f=busyBurst({always:true});await f.client.refresh();const action=toggle(f);await tick();
  assert.equal(f.posts.length,1);f.client.logout();assert.equal(await action,false);await tick();
  f.timers.fire();await tick();assert.equal(f.posts.length,1);assert.equal(f.timers.count,0);
});

test('последнее желание во время busy отправляется после подтверждения первоначального с отдельным UUID',async()=>{
  const timers=controlledTimers();let first=true;
  const f=fixture({timers,replyPost(body,h){if(first){first=false;return {protocol:'team-marks-v1',ok:false,error:'busy'};}return h.post(body);}});
  await f.client.refresh();const a=toggle(f);await tick();const b=toggle(f);timers.fire();await tick();
  assert.deepEqual(await Promise.all([a,b]),[true,true]);await tick();
  assert.equal(f.posts.length,3);assert.equal(f.posts[0].init.body,f.posts[1].init.body);
  assert.notEqual(f.posts[1].body.requestId,f.posts[2].body.requestId);
  assert.equal(f.posts[2].body.state,'снять');assert.equal(f.h.read(f.key).own.length,0);
});

test('после busy сетевой сбой прекращает повторы; ручной повтор сохраняет прежний UUID',async()=>{
  const timers=controlledTimers();let attempt=0;
  const f=fixture({timers,replyPost(body,h){attempt++;if(attempt===1)return {protocol:'team-marks-v1',ok:false,error:'busy'};
    if(attempt===2)throw Error('network');return h.post(body);}});
  await f.client.refresh();const action=toggle(f);await tick();timers.fire();await tick();
  assert.equal(await action,false);timers.fire();await tick();assert.equal(f.posts.length,1);
  assert.equal(await f.client.write(want,{retry:true}),true);await tick();
  assert.equal(f.posts[0].init.body,f.posts[1].init.body);assert.equal(f.h.sheets.get('Журнал').getLastRow(),2);
});

test('дедлайн 20 секунд включает задержки busy и не запускает запрос после истечения',async()=>{
  const f=busyBurst({always:true});await f.client.refresh();const action=toggle(f);await tick();
  f.timers.fire(20000);await tick();assert.equal(await action,false);
  assert.equal(f.posts.length,1);assert.equal(f.timers.count,0);
});


test('отзыв доступа после busy отменяет все незавершённые отметки',async()=>{
  const timers=controlledTimers();let first=true;
  const f=fixture({timers,replyPost(body,h){if(first){first=false;return {protocol:'team-marks-v1',ok:false,error:'busy'};}return h.post(body);}});
  await f.client.refresh();const action=toggle(f);await tick();
  f.h.sheets.get('Участники').getRange(2,4).setValue('нет');timers.fire();await tick();
  assert.equal(await action,false);assert.equal(f.client.state().hasKey,false);
  assert.equal(f.client.state().operations.length,0);assert.equal(timers.count,0);
});

test('прочие отказы API автоматически не повторяются',async()=>{
  for(const error of ['rate_limit','invalid_race','mark_limit','storage_unavailable']){
    const timers=controlledTimers();const f=fixture({timers,replyPost(){return {protocol:'team-marks-v1',ok:false,error};}});
    await f.client.refresh();assert.equal(await toggle(f),false);timers.fire();await tick();assert.equal(f.posts.length,1);
  }
});
