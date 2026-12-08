const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),crypto=require('node:crypto');
const assert=require('node:assert/strict');const {test}=require('node:test');const {harness}=require('./team-harness.cjs');
const plain=v=>JSON.parse(JSON.stringify(v));
function fixture(){const h=harness(),a=h.add(1,'А'),b=h.add(2,'Б');h.ctx.enableTeamFastStore();h.read(a);return {h,a,b};}
const record=(h,id=1)=>h.ctx.TeamFastCodec.decode(h.props['TEAM_FAST_P_'+id],id);
const sheetReads=h=>h.state.calls.filter(c=>c.method==='getValues').map(c=>c.sheet);

test('перенос проверяет точный состав/даты и сохраняет сводку и личные отметки',()=>{
  const h=harness(),a=h.add(1,'А'),b=h.add(2,'Б');h.post(h.make(a));h.post(h.make(b,{kind:'купил',distanceId:11}));
  const before=h.read(a);h.ctx.enableTeamFastStore();const after=h.read(a);
  assert.deepEqual(after.races,before.races);assert.deepEqual(after.own,before.own);
  assert.equal(h.props.TEAM_STORE,'fast');assert.equal(record(h).logs.length,0);
  assert.equal(h.ctx.ScriptApp.getProjectTriggers()[0].interval,1);h.ctx.enableTeamFastStore();assert.equal(h.ctx.ScriptApp.getProjectTriggers().length,1);
  assert.match(h.sheets.get('Отметки').cells[0][6],/Только для просмотра/);
});

test('тёплая запись: одно сохранение свойства, без чтения/записи Sheets; чтение без общей блокировки',()=>{
  const {h,a}=fixture();h.state.calls=[];const reply=h.post(h.make(a));assert.equal(reply.ok,true);
  assert.deepEqual(sheetReads(h),[]);assert.equal(h.state.calls.filter(c=>c.method==='setProperty').length,1);
  assert.equal(h.state.calls.filter(c=>c.method==='setValues'||c.method==='flush').length,0);
  assert.equal(record(h).marks.length,1);assert.equal(record(h).logs.length,1);
  h.state.busy=true;assert.equal(h.read(a).ok,true);assert.equal(h.read().ok,true);assert.equal(h.post(h.make(a)).error,'busy');
});

test('гость не получает ники, own, данные участника и приватные точки при тёплом личном кэше',()=>{
  const {h,a}=fixture();h.post(h.make(a));h.read(a);const guest=h.read();
  assert.equal(guest.ok,true);assert.equal(guest.me,undefined);assert.equal(guest.own,undefined);assert.equal(guest.races[900001].want.members,undefined);
  assert.equal(JSON.stringify(guest).includes('"nick"'),false);
});

test('параллельные участники: состояние перечитывается в короткой блокировке, обе записи сохраняются',()=>{
  const {h,a,b}=fixture();let fired=false;const get=h.ctx.teamFastHistory_;
  h.ctx.teamFastHistory_=function(...args){const value=get(...args);if(!fired){fired=true;assert.equal(h.post(h.make(b,{kind:'купил',distanceId:11})).ok,true);}return value;};
  assert.equal(h.post(h.make(a)).ok,true);const reply=h.read(a);
  assert.equal(reply.races[900001].want.count,1);assert.equal(reply.races[900001].run.count,1);
  assert.equal(record(h,1).marks.length,1);assert.equal(record(h,2).marks.length,1);
});

test('повтор до/после экспорта и после потери кэша не переворачивает более новую отметку',()=>{
  const {h,a}=fixture();const put=h.make(a);h.post(put);h.post(h.make(a,{state:'снять'}));
  assert.equal(h.post(put).receipt.duplicate,true);assert.equal(h.read(a).own.length,0);
  h.ctx.syncTeamFastStore();assert.equal(record(h).logs.length,0);h.cache.clear();
  const after=h.post(put);assert.equal(after.receipt.duplicate,true);assert.equal(after.own.length,0);
  assert.equal(h.ctx.teamJournal_(h.book).length,2);
  assert.equal(h.post({...put,state:'снять'}).error,'request_conflict');
});

test('история повторов остаётся только в кэше/архиве: нет постоянного ledger в Properties',()=>{
  const {h,a}=fixture();const req=h.make(a);h.post(req);assert.equal(record(h).logs.length,1);h.ctx.syncTeamFastStore();
  assert.equal(record(h).logs.length,0);assert.equal(Object.keys(record(h)).includes('receipts'),false);
  assert.ok([...h.cache.keys()].some(k=>k.startsWith('fast:history:')));assert.equal(h.ctx.teamJournal_(h.book)[0].requestId,req.requestId);
});

for(const failure of ['journal','marks','flush','cleanup'])test('сбой переноса '+failure+': журнал остаётся до подтверждения; следующий запуск без дубля',()=>{
  const {h,a}=fixture();const req=h.make(a);h.post(req);
  if(failure==='journal'||failure==='marks')h.state.fail=r=>r.sheet.name===(failure==='journal'?'Журнал':'Отметки');
  if(failure==='flush')h.state.failFlush=()=>true;
  if(failure==='cleanup')h.state.failProperty=(k)=>k==='TEAM_FAST_P_1';
  assert.throws(()=>h.ctx.syncTeamFastStore());assert.equal(record(h).logs.length,1);
  assert.equal(h.props.TEAM_FAST_SYNC_LEASE,undefined);h.ctx.syncTeamFastStore();
  assert.equal(record(h).logs.length,0);assert.equal(h.ctx.teamJournal_(h.book).filter(e=>e.requestId===req.requestId).length,1);
  assert.equal(h.ctx.teamMarks_(h.book).length,1);
});

test('повреждённое подтверждение Sheets не разрешает удалить ожидающий журнал',()=>{
  const {h,a}=fixture();h.post(h.make(a));const getter=h.ctx.teamJournal_;let count=0;
  h.ctx.teamJournal_=function(...args){const rows=getter(...args);if(++count===2&&rows[0])rows[0].fingerprint='bad';return rows;};
  assert.throws(()=>h.ctx.syncTeamFastStore());assert.equal(record(h).logs.length,1);
});

test('новая запись во время экспорта не блокируется, не удаляется и попадёт в следующий перенос',()=>{
  const {h,a}=fixture();h.post(h.make(a));let during;
  h.state.fail=r=>{if(r.sheet.name==='Отметки'){h.state.fail=null;during=h.post(h.make(a,{kind:'купил',distanceId:11}));}return false;};
  h.ctx.syncTeamFastStore();assert.equal(during.ok,true);assert.equal(record(h).marks.length,2);assert.equal(record(h).logs.length,1);
  assert.equal(h.ctx.teamMarks_(h.book).length,1);h.ctx.syncTeamFastStore();assert.equal(h.ctx.teamMarks_(h.book).length,2);assert.equal(record(h).logs.length,0);
});

test('откат сначала подтверждает отметки/журнал, затем включает sheet; старый запрос безопасен',()=>{
  const {h,a}=fixture();const req=h.make(a);h.post(req);h.post(h.make(a,{state:'снять'}));h.post(h.make(a,{kind:'купил',distanceId:11}));
  const before=h.read(a);h.ctx.disableTeamFastStore();assert.equal(h.props.TEAM_STORE,'sheet');const after=h.read(a);
  assert.deepEqual(after.own,before.own);assert.deepEqual(after.races,before.races);assert.equal(h.ctx.teamJournal_(h.book).length,3);
  assert.equal(h.post(req).receipt.duplicate,true);assert.equal(h.read(a).own.some(m=>m.kind==='хочу'),false);
  assert.doesNotThrow(()=>h.ctx.disableTeamFastStore());
});

test('неудачный откат остаётся в maintenance и возобновляется без потери данных',()=>{
  const {h,a}=fixture();h.post(h.make(a));h.state.failFlush=()=>true;assert.throws(()=>h.ctx.disableTeamFastStore());
  assert.equal(h.props.TEAM_STORE,'maintenance');assert.equal(h.post(h.make(a)).error,'busy');assert.equal(h.read(a).ok,false);
  h.ctx.disableTeamFastStore();assert.equal(h.props.TEAM_STORE,'sheet');assert.equal(h.read(a).own.length,1);
});

test('ручной TEAM_STORE=sheet не открывает устаревшую таблицу',()=>{
  const {h,a}=fixture();h.post(h.make(a));h.props.TEAM_STORE='sheet';
  assert.equal(h.read(a).error,'fast_rollback_required');assert.equal(h.post(h.make(a)).error,'fast_rollback_required');
  h.ctx.disableTeamFastStore();assert.equal(h.read(a).own.length,1);
});

test('150 отметок: повтор и снятие разрешены, 151-я отвергается без изменения состояния',()=>{
  const {h,a}=fixture();const codec=h.ctx.TeamFastCodec;
  const marks=Array.from({length:150},(_,i)=>({raceId:i+1,participantId:1,kind:'хочу',distanceId:null,updatedAt:h.state.now}));
  h.props.TEAM_FAST_P_1=codec.encode({rev:1,archive:1,marks,logs:[]});h.props.TEAM_MODE='live';
  const before=h.props.TEAM_FAST_P_1;const reply=h.post(h.make(a));assert.equal(reply.error,'mark_limit');assert.match(reply.message,/150/);assert.equal(h.props.TEAM_FAST_P_1,before);
  assert.equal(h.post(h.make(a,{raceId:1,state:'снять'})).ok,true);assert.equal(h.post(h.make(a)).ok,true);assert.equal(record(h).marks.length,150);
});

test('перенос 151 отметки останавливается до включения fast и не удаляет листы',()=>{
  const h=harness(),a=h.add(1);const rows=Array.from({length:151},(_,i)=>[i+1,1,'хочу','',new Date(h.state.now)]);
  h.sheets.get('Отметки').getRange(2,1,151,5).setValues(rows);
  assert.throws(()=>h.ctx.enableTeamFastStore(),e=>e.code==='mark_limit');assert.equal(h.props.TEAM_STORE,'sheet');assert.equal(h.ctx.teamMarks_(h.book).length,151);
});

test('ограничение скорости остаётся после переноса журнала и вытеснения кэша',()=>{
  const {h,a}=fixture();for(let i=0;i<60;i++)assert.equal(h.post(h.make(a,{state:i%2?'снять':'поставить'})).ok,true);
  h.ctx.syncTeamFastStore();h.cache.clear();assert.equal(h.post(h.make(a)).error,'rate_limit');h.state.now+=60001;assert.equal(h.post(h.make(a)).ok,true);
});

test('ручное отключение доступа действует не позже 60 секунд, меню сбрасывает кэш немедленно',()=>{
  const {h,a}=fixture();h.sheets.get('Участники').getRange(2,4).setValue('нет');assert.equal(h.read(a).ok,true);
  h.state.now+=60000;assert.equal(h.read(a).error,'inactive');h.sheets.get('Участники').getRange(2,4).setValue('да');
  h.ctx.teamInvalidate_();assert.equal(h.read(a).ok,true);
  h.state.selection=h.sheets.get('Участники').getRange(2,2);h.ctx.disableTeamParticipant();assert.equal(h.read(a).error,'inactive');
});

test('перевыпуск ссылки из меню отзывает прежний ключ без ожидания кэша',()=>{
  const {h,a}=fixture();h.state.ui=true;h.state.selection=h.sheets.get('Участники').getRange(2,2);h.ctx.issueTeamLink();assert.equal(h.read(a).error,'invalid_key');
});

test('порог 70% фиксируется одной записью и остаётся видимым после освобождения места до подтверждения владельцем',()=>{
  const {h,a}=fixture();for(let i=0;i<44;i++)h.props['FILL_'+i]='a'.repeat(8000);
  h.state.calls=[];assert.equal(h.post(h.make(a)).ok,true);assert.equal(h.state.calls.filter(c=>c.method==='setProperty').length,1);assert.ok(record(h).peak>350000);
  for(let i=0;i<44;i++)delete h.props['FILL_'+i];h.ctx.syncTeamFastStore();
  assert.match(h.sheets.get('Сводка').cells[8][1],/70%/);assert.ok(h.state.toasts.length>0);assert.ok(record(h).peak>350000);
  h.ctx.acknowledgeTeamFastWarning();assert.equal(record(h).peak,0);assert.equal(h.ctx.teamFastStatus_(h.book,h.props).warning,false);
});

test('общий предохранитель 480 КБ возвращает явную ошибку до фиксации запроса',()=>{
  const {h,a}=fixture();for(let i=0;i<61;i++)h.props['FILL_'+i]='a'.repeat(8000);
  const before=h.props.TEAM_FAST_P_1;assert.equal(h.post(h.make(a)).error,'fast_full');assert.equal(h.props.TEAM_FAST_P_1,before);assert.equal(record(h).logs.length,0);
});

test('переполнение одного record не превышает 8800 байт и не теряет уже принятый журнал',()=>{
  const {h,a}=fixture();let error;
  for(let i=0;i<500;i++){h.state.now+=1001;const reply=h.post(h.make(a,{requestId:'z'.repeat(70)+i.toString().padStart(10,'0')}));if(!reply.ok){error=reply.error;break;}}
  assert.equal(error,'fast_backlog');assert.ok(h.props.TEAM_FAST_P_1.length<=8800);const count=record(h).logs.length;assert.ok(count>0);
  h.ctx.syncTeamFastStore();assert.equal(record(h).logs.length,0);assert.equal(h.ctx.teamJournal_(h.book).length,count);
});

test('числовые новые части timing не раскрывают ключи и ники',()=>{
  const {h,a}=fixture();h.props.TEAM_TIMING='да';const reply=h.post(h.make(a));assert.equal(reply.ok,true);
  for(const name of ['fastRead','fastWrite','commit','summary'])assert.equal(typeof reply.timing.steps[name],'number');
  const text=JSON.stringify(reply.timing);assert.equal(text.includes(a),false);assert.equal(text.includes('А'),false);
});

test('кодек сохраняет точные даты, нестандартные старые requestId и обнаруживает порчу',()=>{
  const {h}=fixture(),codec=h.ctx.TeamFastCodec;
  const log={raceId:2,participantId:1,kind:'купил',distanceId:3,requestId:'Old-REQUEST-12345678',at:123456789,state:'снять',changed:true,validation:'по формату'};
  const encoded=codec.encode({rev:7,archive:4,marks:[{raceId:2,kind:'купил',distanceId:3,updatedAt:123450001}],logs:[log]});
  const decoded=codec.decode(encoded,1);assert.equal(decoded.logs[0].at,log.at);assert.equal(decoded.logs[0].requestId,log.requestId);assert.equal(decoded.marks[0].updatedAt,123450001);
  assert.throws(()=>codec.decode('!'+encoded.slice(1),1));assert.throws(()=>codec.decode(encoded.slice(0,-8)+'AAAAAAAA',1));
  assert.throws(()=>codec.encode({rev:1,archive:1,marks:[decoded.marks[0],decoded.marks[0]],logs:[]}));
});

test('неопределённый исход сохранения свойства: повтор находит уже принятое действие и не создаёт второй журнал',()=>{
  const {h,a}=fixture(),properties=h.ctx.teamProps_(),set=properties.setProperty;let fail=true;
  properties.setProperty=function(k,v){const result=set.call(this,k,v);if(k==='TEAM_FAST_P_1'&&fail){fail=false;throw Error('lost reply');}return result;};
  const req=h.make(a);assert.equal(h.post(req).ok,false);assert.equal(record(h).logs.length,1);
  const repeat=h.post(req);assert.equal(repeat.ok,true);assert.equal(repeat.receipt.duplicate,true);assert.equal(record(h).logs.length,1);
});

test('успешная копия журнала без успешного подтверждения отметок не очищает очередь',()=>{
  const {h,a}=fixture();h.post(h.make(a));let corrupted=false;
  const read=h.ctx.teamMarks_;h.ctx.teamMarks_=function(...args){const result=read(...args);if(!corrupted){corrupted=true;return [];}return result;};
  assert.throws(()=>h.ctx.syncTeamFastStore());assert.equal(record(h).logs.length,1);assert.equal(h.ctx.teamJournal_(h.book).length,1);
  h.ctx.syncTeamFastStore();assert.equal(record(h).logs.length,0);assert.equal(h.ctx.teamJournal_(h.book).length,1);
});

test('сбой после очистки очереди одного участника не теряет журнал другого',()=>{
  const {h,a,b}=fixture();h.post(h.make(a));h.post(h.make(b));h.state.failProperty=k=>k==='TEAM_FAST_P_2';
  assert.throws(()=>h.ctx.syncTeamFastStore());assert.equal(record(h,1).logs.length,0);assert.equal(record(h,2).logs.length,1);
  assert.equal(h.ctx.teamJournal_(h.book).length,2);h.ctx.syncTeamFastStore();assert.equal(record(h,2).logs.length,0);assert.equal(h.ctx.teamJournal_(h.book).length,2);
});

test('вторая задача экспорта не вмешивается в действующую; чтение остаётся доступно',()=>{
  const {h,a}=fixture();h.post(h.make(a));let checked=false;
  h.state.fail=r=>{if(r.sheet.name==='Отметки'){h.state.fail=null;assert.throws(()=>h.ctx.syncTeamFastStore(),e=>e.code==='busy');assert.equal(h.read(a).ok,true);checked=true;}return false;};
  h.ctx.syncTeamFastStore();assert.equal(checked,true);assert.equal(record(h).logs.length,0);
});

test('после последнего сбоя отката его можно закончить повторно без включения fast',()=>{
  const {h,a}=fixture();h.post(h.make(a));const flush=h.ctx.SpreadsheetApp.flush;let count=0;
  h.ctx.SpreadsheetApp.flush=function(){if(++count===3)throw Error('last flush');return flush();};
  assert.throws(()=>h.ctx.disableTeamFastStore());assert.equal(h.props.TEAM_STORE,'maintenance');assert.equal(JSON.parse(h.props.TEAM_FAST_META).active,false);
  assert.doesNotThrow(()=>h.ctx.disableTeamFastStore());assert.equal(h.props.TEAM_STORE,'sheet');assert.equal(h.read(a).own.length,1);
});

test('отсутствующий триггер или сбой начальной записи не переключают на неполное хранилище',()=>{
  for(const where of ['trigger','record']){
    const h=harness(),key=h.add(1);h.post(h.make(key));
    if(where==='trigger')h.ctx.ScriptApp.newTrigger=()=>{throw Error('authorization');};
    else{const p=h.ctx.teamProps_();p.setProperties=()=>{throw Error('properties');};}
    assert.throws(()=>h.ctx.enableTeamFastStore());assert.equal(h.props.TEAM_STORE,'sheet');assert.equal(h.read(key).own.length,1);
  }
});

test('расчёт 90 участников выполняется в CI и включает резерв, журнал и универсальную границу одного значения',()=>{
  const report=JSON.parse(require('node:child_process').execFileSync(process.execPath,[path.join(__dirname,'dense-fast-capacity.cjs')],{encoding:'utf8'}));
  assert.equal(report.participants,90);assert.equal(report.marksLimit,150);assert.ok(report.worst150SafeIntegerIdsBytes<8800);
  assert.ok(report.profiles.find(x=>x.marksPerParticipant===150&&x.pendingLogsPerParticipant===60).fitsHardLimit);
});


test('новая команда того же состояния не меняет дату существующей отметки',()=>{
  const {h,a}=fixture();h.post(h.make(a));const before=record(h).marks[0].updatedAt;h.state.now+=1000;
  const same=h.post(h.make(a));assert.equal(same.receipt.changed,false);assert.equal(record(h).marks[0].updatedAt,before);assert.equal(record(h).logs.length,2);
});

test('перед переключением проверяется именно новая версия рабочего обработчика',()=>{
  const h=harness(),a=h.add(1);h.post(h.make(a));
  h.state.fetch=()=>({getResponseCode:()=>200,getContentText:()=>JSON.stringify({protocol:'team-marks-v1',ok:true,races:{}})});
  assert.throws(()=>h.ctx.enableTeamFastStore(),/развёртывание/);assert.equal(h.props.TEAM_STORE,undefined);assert.equal(h.ctx.teamMarks_(h.book).length,1);
});

test('старую приёмку немедленных листов нельзя случайно запустить в fast',()=>{
  const {h,a}=fixture();h.props.TEAM_CHECK_KEY_ONCE=a;
  assert.throws(()=>h.ctx.runTeamAcceptance(),/только в режиме sheet/);assert.equal(h.props.TEAM_CHECK_KEY_ONCE,a);assert.equal(record(h).logs.length,0);
});

test('подмена поля перенесённой строки при сохранённом fingerprint не очищает журнал',()=>{
  const {h,a}=fixture();h.post(h.make(a));const getter=h.ctx.teamJournal_;let count=0;
  h.ctx.teamJournal_=function(...args){const rows=getter(...args);if(++count===2&&rows[0])rows[0].raceId=99;return rows;};
  assert.throws(()=>h.ctx.syncTeamFastStore());assert.equal(record(h).logs.length,1);
});

test('команда, видимая одновременно в архиве и очереди, не считается дважды в лимите частоты',()=>{
  const {h,a}=fixture();for(let i=0;i<30;i++)assert.equal(h.post(h.make(a,{state:i%2?'снять':'поставить'})).ok,true);
  let during;h.state.fail=r=>{if(r.sheet.name==='Отметки'){h.state.fail=null;h.cache.clear();during=h.post(h.make(a));}return false;};
  h.ctx.syncTeamFastStore();assert.equal(during.ok,true);assert.equal(record(h).logs.length,1);assert.equal(h.read(a).own.length,1);
});
