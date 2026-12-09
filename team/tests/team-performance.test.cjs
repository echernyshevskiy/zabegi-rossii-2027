const {test}=require('node:test');
const assert=require('node:assert/strict');
const {harness}=require('./team-harness.cjs');
const reads=h=>h.state.calls.filter(c=>c.method==='getValues').map(c=>c.sheet);
function populated() {
  const h=harness(),key=h.add(1);h.post(h.make(key));h.state.calls=[];return {h,key};
}
test('повторный вход не читает журнал, сводка и own используют одно чтение отметок',()=>{
  const {h,key}=populated();h.cache.clear();h.read(key);
  assert.deepEqual(reads(h),['Участники','Отметки']);
  h.state.calls=[];h.read(key);assert.deepEqual(reads(h),['Участники','Отметки']);
  h.read();h.state.calls=[];h.read();assert.deepEqual(reads(h),['Участники']);
});
test('новая запись читает журнал один раз, отметки дважды, повтор — один раз; барьеры записи сохранены',()=>{
  const {h,key}=populated(),request=h.make(key,{kind:'купил',distanceId:11});h.cache.clear();h.post(request);
  assert.equal(reads(h).filter(s=>s==='Журнал').length,1);assert.equal(reads(h).filter(s=>s==='Отметки').length,2);
  assert.equal(h.state.calls.filter(c=>c.method==='flush').length,3);
  h.state.calls=[];h.post(request);assert.equal(reads(h).filter(s=>s==='Журнал').length,1);
  assert.equal(reads(h).filter(s=>s==='Отметки').length,1);assert.equal(h.state.calls.filter(c=>c.method==='flush').length,0);
});
test('нет метки после обновления: старый незавершённый журнал восстанавливается до чтения',()=>{
  const {h,key}=populated();
  h.state.fail=r=>r.sheet.name==='Отметки';
  const buy=h.make(key,{kind:'купил',distanceId:11});assert.equal(h.post(buy).ok,false);
  delete h.props.TEAM_JOURNAL_STATE;
  const reply=h.read(key);assert.equal(reply.ok,true);assert.equal(reply.own.length,2);
  assert.equal(h.props.TEAM_JOURNAL_STATE,'clean');assert.ok(h.ctx.teamJournal_(h.book).every(j=>j.status==='готово'));
});
for (const where of ['pending-row','mark','ready-row','pending-flush','mark-flush','ready-flush','clean-property']) {
  test('восстановление после сбоя '+where+' с тёплым кэшем и потерей CacheService',()=>{
    const {h,key}=populated(),request=h.make(key,{kind:'купил',distanceId:11});h.read(key);h.read();
    if(where==='pending-row') h.state.fail=r=>r.sheet.name==='Журнал'&&r.cols===11;
    if(where==='mark') h.state.fail=r=>r.sheet.name==='Отметки';
    if(where==='ready-row') h.state.fail=r=>r.sheet.name==='Журнал'&&r.col===9;
    if(where.endsWith('-flush')) {let count=0;const target={'pending-flush':1,'mark-flush':2,'ready-flush':3}[where];h.state.failFlush=()=>++count===target;}
    if(where==='clean-property') h.state.failProperty=(k,v)=>k==='TEAM_JOURNAL_STATE'&&v==='clean';
    assert.equal(h.post(request).error,'storage_unavailable');assert.equal(h.props.TEAM_JOURNAL_STATE,'check');
    h.cache.clear();const after=h.read(key);assert.equal(after.ok,true);
    // Если строка журнала не появилась, запрос ещё не принят; остальные точки сохраняют запись.
    assert.equal(after.own.some(m=>m.kind==='купил'),where!=='pending-row');
    const retry=h.post(request);assert.equal(retry.ok,true);assert.equal(h.props.TEAM_JOURNAL_STATE,'clean');
    assert.equal(h.ctx.teamJournal_(h.book).filter(j=>j.requestId===request.requestId).length,1);
    assert.equal(h.ctx.teamMarks_(h.book).filter(m=>m.kind==='купил').length,1);
  });
}
test('сбой установки check происходит до записи в журнал или изменения отметок',()=>{
  const {h,key}=populated(),before=h.ctx.teamJournal_(h.book).length;
  h.state.failProperty=(k,v)=>k==='TEAM_JOURNAL_STATE'&&v==='check';
  assert.equal(h.post(h.make(key,{state:'снять'})).error,'storage_unavailable');
  assert.equal(h.ctx.teamJournal_(h.book).length,before);assert.equal(h.read(key).own.length,1);
});
test('timing включается явно, содержит только числа, не кэшируется и не пишет секреты в логи',()=>{
  const {h,key}=populated();assert.equal(h.read(key).timing,undefined);h.props.TEAM_TIMING='да';
  const reply=h.post(h.make(key,{kind:'купил',distanceId:11}));assert.equal(reply.ok,true);
  assert.equal(typeof reply.timing.serverMs,'number');assert.equal(typeof reply.timing.lockWaitMs,'number');
  assert.ok(Object.values(reply.timing.steps).every(v=>typeof v==='number'&&v>=0));
  const json=JSON.stringify(reply.timing);assert.equal(json.includes(key),false);assert.equal(json.includes('Тест'),false);
  assert.ok(h.state.logs.length>0);
  for(const line of h.state.logs){const log=JSON.parse(line);assert.ok(Object.values(log).every(v=>typeof v==='number'));assert.equal(line.includes(key),false);assert.equal(line.includes('Тест'),false);}
  assert.ok([...h.cache.values()].every(v=>!v.value.includes('serverMs')));
  delete h.props.TEAM_TIMING;assert.equal(h.read(key).timing,undefined);
});
test('замер различает ожидание блокировки и работу с таблицей',()=>{
  const {h,key}=populated();h.props.TEAM_TIMING='да';
  const open=h.ctx.SpreadsheetApp.openById;
  h.ctx.SpreadsheetApp.openById=id=>{h.state.now+=7;return open(id);};
  const getLock=h.ctx.LockService.getScriptLock;
  h.ctx.LockService.getScriptLock=()=>{const lock=getLock();return {
    tryLock(wait){h.state.now+=11;return lock.tryLock(wait);},releaseLock(){lock.releaseLock();}
  };};
  const data=h.read(key);assert.equal(data.timing.lockWaitMs,11);assert.equal(data.timing.steps.open,7);
  assert.equal(data.timing.serverMs,18);
});
test('недоступный CacheService не мешает восстановить незавершённую запись',()=>{
  const {h,key}=populated(),request=h.make(key,{kind:'купил',distanceId:11});
  h.state.fail=r=>r.sheet.name==='Журнал'&&r.col===9;assert.equal(h.post(request).ok,false);
  h.ctx.CacheService.getScriptCache=()=>{throw Error('cache-secret');};
  assert.equal(h.read(key).own.length,2);assert.equal(h.post(request).receipt.duplicate,true);
  assert.equal(h.props.TEAM_JOURNAL_STATE,'clean');
});
