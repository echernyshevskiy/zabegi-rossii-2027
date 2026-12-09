const {test}=require('node:test'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const {harness}=require('./team-harness.cjs');
const record=(h)=>h.ctx.TeamFastCodec.decode(h.props.TEAM_FAST_P_1,1);
function fixture(){const h=harness(),key=h.add(1);h.ctx.enableTeamFastStore();return {h,key};}
function seed(h,key,n=2000){
 const entries=Array.from({length:n},(_,i)=>{const r=h.core.request(h.make(key));return {...r,participantId:1,at:h.state.now-7200000+i*1000,changed:Boolean(i%2),validation:'по каталогу',status:'готово',fingerprint:h.core.fingerprint(r)};});
 h.sheets.get('Журнал').getRange(2,1,n,11).setValues(entries.map(e=>[e.requestId,1,e.raceId,e.kind,e.distanceId||'',e.state,new Date(e.at),e.validation,e.status,e.changed?'да':'нет',e.fingerprint]));
 h.cache.clear();return entries;
}
test('архив больше 30k: компактный кэш частями, 1 чтение на 20 сохранений (5%)',()=>{
 const {h,key}=fixture(),entries=seed(h,key);assert.ok(JSON.stringify(entries).length>30000);h.props.TEAM_TIMING='да';h.cache.clear();
 let misses=0;for(let i=0;i<20;i++){const r=h.post(h.make(key,{state:i%2?'снять':'поставить'}));assert.equal(r.ok,true);if(r.timing.steps.history!==undefined)misses++;}
 assert.equal(misses,1);const m=JSON.parse(h.cache.get('fh2:1:1').value);assert.ok(m.n>1);
 for(let i=0;i<m.n;i++){const part=h.cache.get('fh2:1:1:'+m.g+':'+i).value;assert.ok(part.length<=28000);assert.equal(part.includes('participantId'),false);}
 assert.equal(record(h).logs.length,20);
});
test('часть вытеснена: повтор восстанавливается из таблицы и не меняет более новую отметку',()=>{
 const {h,key}=fixture(),entries=seed(h,key);h.post(h.make(key));
 const m=JSON.parse(h.cache.get('fh2:1:1').value);h.cache.delete('fh2:1:1:'+m.g+':0');
 const req={protocol:'team-marks-v1',key,...entries[0]};for(const k of ['participantId','at','changed','validation','status','fingerprint'])delete req[k];
 const before=JSON.stringify(record(h).marks),r=h.post(req);assert.equal(r.ok,true);assert.equal(r.receipt.duplicate,true);assert.equal(JSON.stringify(record(h).marks),before);
 assert.equal(h.post({...req,state:'снять'}).error,'request_conflict');
});
test('повреждённый/смешанный набор частей не становится неполной историей',()=>{
 const {h,key}=fixture();seed(h,key);h.post(h.make(key));const m=JSON.parse(h.cache.get('fh2:1:1').value);
 const k='fh2:1:1:'+m.g+':0';h.cache.set(k,{value:'[]',until:h.state.now+100000});h.state.calls=[];
 assert.equal(h.post(h.make(key,{state:'снять'})).ok,true);assert.ok(h.state.calls.some(c=>c.method==='getValues'&&c.sheet==='Журнал'));
});
test('срок 24 часа: старый UUIDv7 не применяется после потери кэша; +5 минут часов допустимы',()=>{
 const {h,key}=fixture(),req=h.make(key);assert.equal(h.post(req).ok,true);h.ctx.syncTeamFastStore();h.state.now+=86400001;h.cache.clear();
 const before=JSON.stringify(record(h).marks);assert.equal(h.post(req).error,'request_expired');assert.equal(JSON.stringify(record(h).marks),before);
 const now=h.state.now;h.state.now+=300001;const future=h.make(key);h.state.now=now;assert.equal(h.post(future).error,'request_clock');
 h.state.now+=1;assert.equal(h.post(future).ok,true);
});
test('известный legacy-повтор узнаётся; неизвестный legacy не применяется',()=>{
 const h=harness(),key=h.add(1),req=h.make(key,{requestId:crypto.randomUUID()});assert.equal(h.post(req).ok,true);h.ctx.enableTeamFastStore();h.cache.clear();
 assert.equal(h.post(req).receipt.duplicate,true);assert.equal(h.post({...req,state:'снять'}).error,'request_conflict');
 assert.equal(h.post(h.make(key,{requestId:crypto.randomUUID()})).error,'request_expired');
});
test('компактный архив сохраняет лимит после экспорта, потери кэша и перехода границы минуты',()=>{
 const {h,key}=fixture(),first=h.make(key);assert.equal(h.post(first).ok,true);
 for(let i=1;i<60;i++)assert.equal(h.post(h.make(key,{state:i%2?'снять':'поставить'})).ok,true);
 h.ctx.syncTeamFastStore();h.cache.clear();assert.equal(h.post(first).receipt.duplicate,true);assert.equal(h.post(h.make(key)).error,'rate_limit');
 h.state.now+=59999;assert.equal(h.post(h.make(key)).error,'rate_limit');h.state.now+=1;assert.equal(h.post(h.make(key)).ok,true);
});
test('часы клиента и время принятия разные: подмена старого времени не обходит лимит',()=>{
 const {h,key}=fixture();for(let i=0;i<60;i++){
  const current=h.state.now;h.state.now-=3600000;const req=h.make(key);h.state.now=current;assert.equal(h.post(req).ok,true);
 }h.ctx.syncTeamFastStore();h.cache.clear();assert.equal(h.post(h.make(key)).error,'rate_limit');
});
test('ошибка публикации частей не теряет идемпотентность и не скрывает архив',()=>{
 const {h,key}=fixture(),req=h.make(key);h.post(req);h.ctx.syncTeamFastStore();h.cache.clear();
 const original=h.ctx.CacheService.getScriptCache;
 h.ctx.CacheService.getScriptCache=()=>({...original(),putAll(){throw Error('cache eviction');}});
 assert.equal(h.post(req).receipt.duplicate,true);assert.equal(h.post({...req,state:'снять'}).error,'request_conflict');
});
test('формат UUIDv7 не ухудшает плотную запись: номер запроса всё ещё упакован в 16 байт',()=>{
 const {h,key}=fixture(),req=h.make(key);assert.match(req.requestId,/^[a-f0-9]{8}-[a-f0-9]{4}-7/);
 assert.equal(h.ctx.teamRequestTime_(req.requestId),h.state.now);h.post(req);assert.equal(record(h).logs[0].requestId,req.requestId);
});
test('повторное включение fast не использует кэш предыдущего цикла при неуспехе нового кэширования',()=>{
 const {h,key}=fixture();h.post(h.make(key));h.ctx.disableTeamFastStore();
 const removed=h.make(key,{state:'снять'});h.post(removed);h.post(h.make(key));const old=record(h).archive;
 const cache=h.ctx.CacheService.getScriptCache;h.ctx.CacheService.getScriptCache=()=>({...cache(),putAll(){throw Error('cache unavailable');}});
 h.ctx.enableTeamFastStore();assert.ok(record(h).archive>old);assert.equal(h.post(removed).receipt.duplicate,true);assert.equal(h.read(key).own.length,1);
});
test('истёкший во время подготовки запрос отклоняется до фиксации',()=>{
 const {h,key}=fixture(),now=h.state.now;h.state.now-=86400000-500;const req=h.make(key);h.state.now=now;
 const get=h.ctx.teamFastHistory_;h.ctx.teamFastHistory_=function(...args){const data=get(...args);h.state.now+=1000;return data;};
 assert.equal(h.post(req).error,'request_expired');assert.equal(record(h).logs.length,0);
});
test('после переноса старые части удаляются, новый индекс остаётся доступен',()=>{
 const {h,key}=fixture();h.post(h.make(key));assert.ok(h.cache.has('fh2:1:1'));h.ctx.syncTeamFastStore();
 assert.equal([...h.cache.keys()].some(k=>k==='fh2:1:1'||k.startsWith('fh2:1:1:')),false);assert.ok(h.cache.has('fh2:1:2'));
 h.props.TEAM_TIMING='да';assert.equal(h.post(h.make(key)).timing.historyHit,1);
});
