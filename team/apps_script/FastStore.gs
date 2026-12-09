// Быстрый режим: один согласованный record участника = отметки + ожидающий журнал.
// Квитанции после экспорта остаются только в кэше; при его потере читается архив таблицы.
var TEAM_FAST_PREFIX='TEAM_FAST_P_';
function teamStoreMode_() {
  const mode=teamProps_().getProperty('TEAM_STORE')||'sheet';
  if(mode==='maintenance')TeamCore.fail('busy');
  if(!['sheet','fast'].includes(mode))TeamCore.fail('not_configured');return mode;
}
function teamFastMeta_(properties) {
  try {const m=JSON.parse(properties.TEAM_FAST_META||'null');if(!m||m.version!==1)TeamCore.fail('not_configured');return m;}
  catch(e){if(e.code)throw e;TeamCore.fail('storage_unavailable');}
}
function teamGuardSheet_() {
  const raw=teamProps_().getProperty('TEAM_FAST_META');
  if(raw&&teamFastMeta_({TEAM_FAST_META:raw}).active)TeamCore.fail('fast_rollback_required');
}
function teamFastRecord_(properties,id) {
  const raw=properties[TEAM_FAST_PREFIX+id];return raw?TeamFastCodec.decode(raw,id):{rev:0,archive:0,marks:[],logs:[]};
}
function teamFastRecords_(properties) {
  return Object.keys(properties).filter(k=>/^TEAM_FAST_P_[1-9]\d*$/.test(k)).map(k=>{const id=Number(k.slice(TEAM_FAST_PREFIX.length));if(!TeamCore.id(id))TeamCore.fail('storage_unavailable');return {id,record:teamFastRecord_(properties,id)};});
}
function teamFastPeople_(version,getBook,t) {
  const key='fast:people:'+version;
  let people=teamGetCache_(key);
  if(!people||!Number.isFinite(people.at)||Date.now()-people.at<0||Date.now()-people.at>=60000) {
    people={at:Date.now(),rows:t.measure('people',()=>teamPeople_(getBook()))};teamPutCache_(key,people,60);
  }
  return people;
}
function teamWake_(value) {
  if(!value||value.protocol!=='team-marks-v1'||value.action!=='wake'||
    Object.keys(value).some(k=>!['protocol','action'].includes(k)))TeamCore.fail('invalid_request');
  teamStoreMode_();
  const config=teamConfig_(),version=teamProps_().getProperty('TEAM_CACHE_VERSION')||'initial';
  const t=teamTiming_();
  teamFastPeople_(version,()=>teamBook_(config),t);
  return {protocol:'team-marks-v1',ok:true,awake:1};
}
function teamFastEnv_(config,properties,t) {
  let book;
  const getBook=()=>book||(book=t.measure('open',()=>teamBook_(config)));
  const version=properties.TEAM_CACHE_VERSION||'initial';
  const people=teamFastPeople_(version,getBook,t);
  let points=teamGetCache_('fast:points:'+version);
  if(!points||!Number.isFinite(points.at)||Date.now()-points.at<0||Date.now()-points.at>=60000) {
    points={at:Date.now(),rows:t.measure('points',()=>teamPoints_(getBook()))};teamPutCache_('fast:points:'+version,points,60);
  }
  return {people:people.rows,points:points.rows,getBook,version};
}
// Компактные квитанции: [requestId, точный отпечаток, время принятия, два бита ответа].
var TEAM_REQUEST_AGE=24*3600000;
function teamRequestTime_(id) {
  if(!/^[a-f0-9]{8}-[a-f0-9]{4}-7[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(id))return null;
  return parseInt(id.slice(0,8)+id.slice(9,13),16);
}
function teamRequestFresh_(request,now,known) {
  const stamp=teamRequestTime_(request.requestId);
  if(stamp!==null){
    if(stamp>now+300000)TeamCore.fail('request_clock');
    if(now-stamp>TEAM_REQUEST_AGE)TeamCore.fail('request_expired');
  }else if(!known||now-known.at>TEAM_REQUEST_AGE)TeamCore.fail('request_expired');
}
function teamHistoryKeep_(entry,now) {
  const stamp=teamRequestTime_(entry.requestId);
  return now-entry.at<60000||now-(stamp===null?entry.at:stamp)<=TEAM_REQUEST_AGE;
}
function teamHistoryTuple_(entry) {
  if(entry.fingerprint!==TeamCore.fingerprint(entry))TeamCore.fail('storage_unavailable');
  return [entry.requestId,entry.raceId.toString(36)+'.'+(entry.distanceId||0).toString(36)+'.'+(entry.state==='поставить'?1:0),
    entry.at,(entry.changed?1:0)+(entry.validation==='по каталогу'?2:0)];
}
function teamHistoryEntry_(tuple,id) {
  if(!Array.isArray(tuple)||tuple.length!==4||typeof tuple[0]!=='string'||!/^[a-zA-Z0-9-]{16,80}$/.test(tuple[0])||
    typeof tuple[1]!=='string'||!Number.isSafeInteger(tuple[2])||tuple[2]<0||![0,1,2,3].includes(tuple[3]))throw Error('cache');
  const match=tuple[1].match(/^([0-9a-z]+)\.([0-9a-z]+)\.([01])$/);if(!match)throw Error('cache');
  const raceId=parseInt(match[1],36),distance=parseInt(match[2],36);
  if(!TeamCore.id(raceId)||!Number.isSafeInteger(distance)||distance<0||raceId.toString(36)!==match[1]||distance.toString(36)!==match[2])throw Error('cache');
  const entry={requestId:tuple[0],raceId,participantId:id,kind:distance?'купил':'хочу',distanceId:distance||null,
    state:match[3]==='1'?'поставить':'снять',at:tuple[2],changed:Boolean(tuple[3]&1),
    validation:tuple[3]&2?'по каталогу':'по формату',status:'готово'};
  entry.fingerprint=TeamCore.fingerprint(entry);return entry;
}
function teamHistoryKey_(id,archive){return 'fh2:'+id+':'+archive;}
function teamHistoryDrop_(id,archive,partsOnly) {
  try{
    const cache=CacheService.getScriptCache(),key=teamHistoryKey_(id,archive),m=partsOnly||JSON.parse(cache.get(key)||'null');
    if(!m||m.v!==2||!Number.isInteger(m.n)||m.n<1||m.n>800||!/^[a-f0-9-]{36}$/.test(m.g))return;
    cache.removeAll([...Array.from({length:m.n},(_,i)=>key+':'+m.g+':'+i),...(partsOnly?[]:[key])]);
  }catch{}
}
function teamHistoryPrime_(id,archive,rows,now) {
  try{
    const unique=new Map();
    for(const e of rows)if(e.participantId===id&&e.status==='готово'&&teamHistoryKeep_(e,now)){
      const tuple=teamHistoryTuple_(e),old=unique.get(e.requestId);
      if(old&&JSON.stringify(old)!==JSON.stringify(tuple))TeamCore.fail('storage_unavailable');unique.set(e.requestId,tuple);
    }
    const parts=[];let group=[],size=2;
    for(const tuple of unique.values()){
      const length=JSON.stringify(tuple).length+1;
      if(size+length>28000){parts.push(JSON.stringify(group));group=[];size=2;}
      group.push(tuple);size+=length;
    }
    if(group.length||!parts.length)parts.push(JSON.stringify(group));
    if(parts.length>800)return false;
    const cache=CacheService.getScriptCache(),key=teamHistoryKey_(id,archive),generation=Utilities.getUuid();
    let prior;try{prior=JSON.parse(cache.get(key)||'null');}catch{}
    const values=Object.fromEntries(parts.map((value,index)=>[key+':'+generation+':'+index,value]));
    cache.putAll(values,21600);
    // Манифест публикуется последним; поколения исключают смешение параллельных загрузок.
    cache.put(key,JSON.stringify({v:2,g:generation,n:parts.length,count:unique.size,at:now,
      hash:teamHash_(parts.join(''),'history-v2')}),21600);
    if(prior)teamHistoryDrop_(id,archive,prior);
    return true;
  }catch{return false;}
}
function teamHistoryCached_(id,archive,now) {
  try{
    const cache=CacheService.getScriptCache(),key=teamHistoryKey_(id,archive),m=JSON.parse(cache.get(key)||'null');
    if(!m||m.v!==2||!Number.isInteger(m.n)||m.n<1||m.n>800||!Number.isInteger(m.count)||m.count<0||
      !Number.isSafeInteger(m.at)||m.at>now||now-m.at>=21600000||!/^[a-f0-9-]{36}$/.test(m.g))return null;
    const keys=Array.from({length:m.n},(_,i)=>key+':'+m.g+':'+i),values=cache.getAll(keys);
    const parts=keys.map(k=>values[k]);
    if(parts.some(p=>typeof p!=='string'||p.length>28000)||teamHash_(parts.join(''),'history-v2')!==m.hash)return null;
    const tuples=parts.flatMap(p=>{const a=JSON.parse(p);if(!Array.isArray(a))throw Error('cache');return a;});
    if(tuples.length!==m.count||new Set(tuples.map(t=>t[0])).size!==tuples.length)return null;
    return tuples.map(t=>teamHistoryEntry_(t,id)).filter(e=>teamHistoryKeep_(e,now));
  }catch{return null;}
}
function teamFastHistory_(id,archive,getBook,t) {
  const now=Date.now(),cached=t.measure('historyCache',()=>teamHistoryCached_(id,archive,now));
  t.timing.historyHit=cached===null?0:1;
  if(cached!==null)return cached;
  const rows=t.measure('history',()=>teamJournal_(getBook()).filter(e=>e.participantId===id&&e.status==='готово'));
  teamHistoryPrime_(id,archive,rows,now);
  return rows.filter(e=>teamHistoryKeep_(e,now));
}

function teamFastSnapshot_(properties,config,env,member,t) {
  const marks=t.measure('fastRead',()=>teamFastRecords_(properties).flatMap(item=>item.record.marks));
  const shared=t.measure('summary',()=>TeamCore.summary(env.people,marks,env.points,Boolean(member),config.publicDetails));
  const response={protocol:TeamCore.protocol,ok:true,...shared,mode:config.mode,updatedAt:new Date().toISOString()};
  if(member){response.me={id:member.id,nick:member.nick};response.own=TeamCore.own(marks,member.id);}
  return response;
}
function teamFastRead_(key) {
  const t=teamTiming_(),config=t.measure('config',teamConfig_),properties=teamProps_().getProperties();
  if(!teamFastMeta_(properties).active)TeamCore.fail('not_configured');
  if(key&&(typeof key!=='string'||!/^[a-f0-9]{64}$/.test(key)))TeamCore.fail('invalid_key');
  const env=teamFastEnv_(config,properties,t),member=key?TeamCore.authenticate(env.people,teamHash_(key,config.salt),true):null;
  const pending=member&&member.status==='ожидает';
  const result=teamFastSnapshot_(properties,config,env,pending?null:member,t);
  if(pending){result.me={id:member.id,nick:member.nick,status:'pending'};result.own=[];}
  return t.finish(result);
}
function teamFastWrite_(value,trace) {
  const request=TeamCore.request(value),t=teamTiming_(trace),config=t.measure('config',teamConfig_),p=teamProps_();
  const before=p.getProperties();if(!teamFastMeta_(before).active)TeamCore.fail('not_configured');
  const env=teamFastEnv_(config,before,t),member=TeamCore.authenticate(env.people,teamHash_(value.key,config.salt));
  const previous=teamFastRecord_(before,member.id);
  // При тёплом кэше это не читает таблицу. Потеря кэша не разрешает исполнить старый запрос заново.
  if(teamRequestTime_(request.requestId)!==null)teamRequestFresh_(request,Date.now(),null);
  const history=teamFastHistory_(member.id,previous.archive,env.getBook,t);
  const known=[...history,...previous.logs].find(e=>e.requestId===request.requestId);
  teamRequestFresh_(request,Date.now(),known);
  const seen=Boolean(known);
  const catalog=seen?null:t.measure('catalog',()=>teamCatalog_(config,Date.now()));
  const outcome=teamLocked_(function(){
    const properties=p.getProperties();
    if(properties.TEAM_STORE!=='fast'||!teamFastMeta_(properties).active)TeamCore.fail('busy');
    if((properties.TEAM_CACHE_VERSION||'initial')!==env.version)TeamCore.fail('busy');
    const record=teamFastRecord_(properties,member.id);
    if(record.archive!==previous.archive)TeamCore.fail('busy');
    const byRequest=new Map();
    for(const entry of [...history,...record.logs]){
      const prior=byRequest.get(entry.requestId);
      if(prior&&prior.fingerprint!==entry.fingerprint)TeamCore.fail('storage_unavailable');
      byRequest.set(entry.requestId,entry);
    }
    // Между копированием и очисткой одна команда может быть и в архиве, и в очереди.
    teamRequestFresh_(request,Date.now(),byRequest.get(request.requestId));
    const planned=TeamCore.plan(request,member,record.marks,[...byRequest.values()],catalog,Date.now());
    if(!planned.duplicate){
      const nextMarks=planned.entry.changed?TeamCore.apply(record.marks,planned.entry):record.marks;
      if(nextMarks.length>TeamFastCodec.maxMarks)TeamCore.fail('mark_limit');
      record.marks=nextMarks;record.logs.push({...planned.entry,status:'готово'});record.rev++;
      let encoded=t.measure('fastWrite',()=>TeamFastCodec.encode(record));
      let next={...properties,[TEAM_FAST_PREFIX+member.id]:encoded};
      const used=TeamFastCodec.usage(next);
      if(used>350000){record.peak=Math.max(record.peak||0,used);encoded=TeamFastCodec.encode(record);next={...properties,[TEAM_FAST_PREFIX+member.id]:encoded};}
      if(TeamFastCodec.usage(next)>TeamFastCodec.hardLimit)TeamCore.fail('fast_full');
      // Единственная долговечная фиксация API-записи: состояние и журнал не расходятся.
      t.measure('commit',()=>p.setProperty(TEAM_FAST_PREFIX+member.id,encoded));teamTracePhase_(trace,3);
      properties[TEAM_FAST_PREFIX+member.id]=encoded;
    }
    return {properties,entry:planned.entry,duplicate:planned.duplicate};
  },t.timing);
  const e=outcome.entry;
  return t.finish({...teamFastSnapshot_(outcome.properties,config,env,member,t),receipt:{requestId:e.requestId,
    duplicate:outcome.duplicate,changed:e.changed,raceId:e.raceId,kind:e.kind,distanceId:e.distanceId,state:e.state,validation:e.validation}});
}
function teamFastCanonical_(marks) {
  return JSON.stringify(marks.map(m=>[m.raceId,m.participantId,m.kind,m.distanceId,m.updatedAt]).sort((a,b)=>JSON.stringify(a).localeCompare(JSON.stringify(b))));
}
function teamFastSetRows_(sheet,rows,width) {
  const count=Math.max(sheet.getLastRow()-1,rows.length);
  if(count){teamEnsureRows_(sheet,count+1);sheet.getRange(2,1,count,width).setValues(Array.from({length:count},(_,i)=>rows[i]||Array(width).fill('')));}
}
function teamFastStatus_(book,properties) {
  const used=TeamFastCodec.usage(properties),percent=Math.ceil(used/TeamFastCodec.storeLimit*100);
  const meta=properties.TEAM_FAST_META?teamFastMeta_(properties):null;
  const peak=meta?.active?Math.max(0,...teamFastRecords_(properties).map(x=>x.record.peak||0)):0;
  const warning=used>350000||peak>350000;
  const message=warning?'ВНИМАНИЕ: порог 70% был превышен. Проверьте журнал и заполнение; доступен возврат в режим таблицы. Предупреждение сохраняется до подтверждения владельцем.':'Запас есть. Перенос журнала выполняется по расписанию.';
  teamSheet_(book,'overview').getRange(8,1,3,2).setValues([['Быстрое хранилище',percent+'%'],['Состояние хранилища',message],['Последняя успешная сверка',meta?.lastSyncAt?new Date(meta.lastSyncAt):'ещё не выполнялась']]);
  if(warning&&typeof book.toast==='function'){try{book.toast(message,'Быстрое хранилище: '+percent+'%',15);}catch(_){/* Постоянное предупреждение остаётся в Сводке и record. */}}
  return {usedBytes:used,percent,warning,message};
}
function showTeamFastStorageStatus() {
  const config=teamConfig_(),book=teamBook_(config),result=teamFastStatus_(book,teamProps_().getProperties());
  SpreadsheetApp.flush();return 'Заполнено '+result.percent+'%. '+result.message;
}
function acknowledgeTeamFastWarning(){
  teamLocked_(function(){const p=teamProps_(),properties=p.getProperties();
    if(TeamFastCodec.usage(properties)>350000)throw Error('Сначала освободите место или вернитесь в режим таблицы: заполнение всё ещё больше 70%.');
    for(const {id,record} of teamFastRecords_(properties))if(record.peak){record.peak=0;p.setProperty(TEAM_FAST_PREFIX+id,TeamFastCodec.encode(record));}
  });
  return showTeamFastStorageStatus();
}
function teamFastJournalMatches_(a,b){
  return Boolean(a)&&['requestId','participantId','raceId','kind','distanceId','state','at','validation','changed','fingerprint','status'].every(k=>a[k]===b[k]);
}
function teamFastSync_(maintenance) {
  const p=teamProps_(),token=Utilities.getUuid();
  const snapshot=teamLocked_(function(){
    const properties=p.getProperties(),meta=teamFastMeta_(properties);
    if(!meta.active)return null;
    if(properties.TEAM_STORE!==(maintenance?'maintenance':'fast'))TeamCore.fail('busy');
    let lease;try{lease=JSON.parse(properties.TEAM_FAST_SYNC_LEASE||'null');}catch(_){TeamCore.fail('storage_unavailable');}
    if(lease&&lease.until>Date.now())TeamCore.fail('busy');
    p.setProperty('TEAM_FAST_SYNC_LEASE',JSON.stringify({token,until:Date.now()+7*60000}));
    return properties;
  });
  if(!snapshot)return;
  try{
    const config=teamConfig_(),book=teamBook_(config),records=teamFastRecords_(snapshot),marks=records.flatMap(x=>x.record.marks);
    const entries=records.flatMap(x=>x.record.logs),journal=teamJournal_(book);
    const key=e=>e.participantId+':'+e.requestId;
    const existing=new Map(journal.map(e=>[key(e),e]));const append=[];
    for(const entry of entries){
      const prior=existing.get(key(entry));
      if(prior){if(!teamFastJournalMatches_(prior,entry))TeamCore.fail('storage_unavailable');}
      else{append.push(entry);existing.set(key(entry),entry);}
    }
    // Медленные операции таблицы выполняются БЕЗ блокировки API-записей.
    const sheet=teamSheet_(book,'journal');
    if(append.length){const row=sheet.getLastRow()+1;teamEnsureRows_(sheet,row+append.length-1);sheet.getRange(row,1,append.length,11).setValues(append.map(e=>[
      e.requestId,e.participantId,e.raceId,e.kind,e.distanceId||'',e.state,new Date(e.at),e.validation,'готово',e.changed?'да':'нет',e.fingerprint]));}
    teamFastSetRows_(teamSheet_(book,'marks'),marks.map(m=>[m.raceId,m.participantId,m.kind,m.distanceId||'',new Date(m.updatedAt)]),5);
    teamSheet_(book,'marks').getRange(1,7).setValue('Только для просмотра. Правки здесь не влияют на сайт');
    SpreadsheetApp.flush();
    const verified=teamJournal_(book),verifiedMap=new Map(verified.map(e=>[key(e),e]));
    for(const entry of entries){const v=verifiedMap.get(key(entry));if(!teamFastJournalMatches_(v,entry))TeamCore.fail('storage_unavailable');}
    if(teamFastCanonical_(teamMarks_(book))!==teamFastCanonical_(marks))TeamCore.fail('storage_unavailable');
    // Кэширование вынесено из блокировки API; версия архива изменится после сверки.
    for(const {id,record} of records)if(record.logs.length)teamHistoryPrime_(id,record.archive+1,verified,Date.now());
    const copied=new Set(entries.map(key));
    teamLocked_(function(){
      const lease=JSON.parse(p.getProperty('TEAM_FAST_SYNC_LEASE')||'null');if(lease?.token!==token)TeamCore.fail('busy');
      const current=p.getProperties();
      if(current.TEAM_STORE!==(maintenance?'maintenance':'fast'))TeamCore.fail('busy');
      for(const {id} of records){
        const record=teamFastRecord_(current,id),remaining=record.logs.filter(e=>!copied.has(key(e)));
        if(remaining.length!==record.logs.length){
          record.logs=remaining;record.archive++;record.rev++;
          const encoded=TeamFastCodec.encode(record);
          p.setProperty(TEAM_FAST_PREFIX+id,encoded);current[TEAM_FAST_PREFIX+id]=encoded;

        }
      }
      const meta=teamFastMeta_(current);meta.lastSyncAt=Date.now();p.setProperty('TEAM_FAST_META',JSON.stringify(meta));
    });
    for(const {id,record} of records)if(record.logs.length)teamHistoryDrop_(id,record.archive);
    teamFastStatus_(book,p.getProperties());SpreadsheetApp.flush();
    return {marks:marks.length,journalCopied:entries.length};
  }finally{
    teamLocked_(function(){const raw=p.getProperty('TEAM_FAST_SYNC_LEASE');if(raw&&JSON.parse(raw).token===token)p.deleteProperty('TEAM_FAST_SYNC_LEASE');});
  }
}
function syncTeamFastStore(){
  const mode=teamProps_().getProperty('TEAM_STORE')||'sheet';if(mode!=='fast')return;
  return teamFastSync_(false);
}
function teamFastTrigger_(){
  const triggers=ScriptApp.getProjectTriggers().filter(t=>t.getHandlerFunction()==='syncTeamFastStore');
  if(!triggers.length)ScriptApp.newTrigger('syncTeamFastStore').timeBased().everyMinutes(1).create();
  for(const duplicate of triggers.slice(1))ScriptApp.deleteTrigger(duplicate);
}
function teamVerifyFastDeployment_(){
  const endpoint=teamProps_().getProperty('TEAM_WEB_APP_URL');
  if(!/^https:\/\/script\.google\.com\/macros\/s\/[\w-]+\/exec$/.test(endpoint||''))throw Error('Укажите TEAM_WEB_APP_URL: существующий рабочий адрес /exec.');
  let data;try{const response=UrlFetchApp.fetch(endpoint,{muteHttpExceptions:true,followRedirects:true});
    if(response.getResponseCode()!==200)throw Error();data=JSON.parse(response.getContentText());
  }catch(_){throw Error('Не удалось проверить рабочее развёртывание. Хранилище не переключено.');}
  if(data.storageProtocol!=='fast-properties-v1')throw Error('Сначала обновите существующее развёртывание новой версией FastStore. Хранилище не переключено.');
}
function enableTeamFastStore(){
  // Сеть ДО блокировки: опубликованный обработчик сам может брать эту блокировку в режиме sheet.
  teamVerifyFastDeployment_();
  return teamLocked_(function(){
    const p=teamProps_(),properties=p.getProperties(),config=teamConfig_(),book=SpreadsheetApp.getActiveSpreadsheet();
    if(!book||book.getId()!==config.bookId)throw Error('Откройте рабочую таблицу календаря.');
    let oldMeta;try{oldMeta=JSON.parse(properties.TEAM_FAST_META||'null');}catch(_){TeamCore.fail('storage_unavailable');}
    if(oldMeta?.active){teamFastRecords_(properties);teamFastTrigger_();p.setProperty('TEAM_STORE','fast');return 'Быстрый режим включён; существующие отметки сохранены.';}
    if(!['sheet','maintenance'].includes(properties.TEAM_STORE||'sheet'))TeamCore.fail('not_configured');
    p.setProperty('TEAM_STORE','maintenance');
    try{
      teamRecover_(book);const people=teamPeople_(book),marks=teamMarks_(book),journal=teamJournal_(book);
      const records={},ids=new Set([...people.filter(x=>TeamCore.id(x.id)).map(x=>x.id),...marks.map(x=>x.participantId)]);
      for(const id of ids){if(!TeamCore.id(id))TeamCore.fail('storage_unavailable');records[TEAM_FAST_PREFIX+id]=TeamFastCodec.encode({rev:1,archive:properties[TEAM_FAST_PREFIX+id]?teamFastRecord_(properties,id).archive+1:1,marks:marks.filter(m=>m.participantId===id),logs:[]});}
      const next={...p.getProperties()};for(const k of Object.keys(next))if(k.startsWith(TEAM_FAST_PREFIX))delete next[k];Object.assign(next,records);
      if(TeamFastCodec.usage(next)+20000>TeamFastCodec.hardLimit)TeamCore.fail('fast_full');
      const decoded=teamFastRecords_(next).flatMap(x=>x.record.marks);
      if(teamFastCanonical_(decoded)!==teamFastCanonical_(marks))TeamCore.fail('storage_unavailable');
      // Сравниваются не только количества, но и точные отметки/даты и сводка команды.
      const points=teamPoints_(book);
      if(JSON.stringify(TeamCore.summary(people,marks,points,true,config.publicDetails))!==JSON.stringify(TeamCore.summary(people,decoded,points,true,config.publicDetails)))TeamCore.fail('storage_unavailable');
      teamFastTrigger_();
      for(const k of Object.keys(p.getProperties()))if(k.startsWith(TEAM_FAST_PREFIX))p.deleteProperty(k);
      p.setProperties(records);
      if(teamFastCanonical_(teamFastRecords_(p.getProperties()).flatMap(x=>x.record.marks))!==teamFastCanonical_(marks))TeamCore.fail('storage_unavailable');
      p.setProperty('TEAM_FAST_META',JSON.stringify({version:1,active:true,createdAt:Date.now(),lastSyncAt:Date.now()}));
      for(const id of ids)teamHistoryPrime_(id,teamFastRecord_(next,id).archive,journal,Date.now());
      teamSheet_(book,'marks').getRange(1,7).setValue('Только для просмотра. Правки здесь не влияют на сайт');
      SpreadsheetApp.flush();teamInvalidate_();p.setProperty('TEAM_STORE','fast');
      return 'Быстрый режим включён. Перенесено отметок: '+marks.length+'. Количества и состав совпали. Листы обновляются по минутному расписанию.';
    }catch(error){
      const raw=p.getProperty('TEAM_FAST_META');const active=raw&&JSON.parse(raw).active;
      p.setProperty('TEAM_STORE',active?'maintenance':'sheet');if(error.code&&TeamCore.messages[error.code])error.message=TeamCore.messages[error.code];throw error;
    }
  });
}
function disableTeamFastStore(){
  const p=teamProps_();
  const alreadySheet=teamLocked_(function(){const props=p.getProperties();
    if(!props.TEAM_FAST_META||(teamFastMeta_(props).active===false&&(props.TEAM_STORE||'sheet')==='sheet'))return true;
    p.setProperty('TEAM_STORE','maintenance');return false;});
  if(alreadySheet)return 'Режим таблицы уже включён.';
  // Если перенос оборвётся, режим остаётся maintenance; старую таблицу сайт не использует.
  teamFastSync_(true);
  return teamLocked_(function(){
    const properties=p.getProperties(),records=teamFastRecords_(properties),config=teamConfig_(),book=teamBook_(config);
    if(properties.TEAM_STORE!=='maintenance'||records.some(x=>x.record.logs.length))TeamCore.fail('busy');
    const marks=records.flatMap(x=>x.record.marks);
    if(teamFastCanonical_(teamMarks_(book))!==teamFastCanonical_(marks))TeamCore.fail('storage_unavailable');
    const meta=teamFastMeta_(properties);meta.active=false;p.setProperty('TEAM_FAST_META',JSON.stringify(meta));
    teamSheet_(book,'marks').getRange(1,7).setValue('');SpreadsheetApp.flush();teamInvalidate_();p.setProperty('TEAM_STORE','sheet');
    return 'Режим таблицы включён. Все принятые отметки и журнал перенесены и проверены.';
  });
}
function teamSetParticipantActive_(active){
  return teamLocked_(function(){const config=teamConfig_(),book=SpreadsheetApp.getActiveSpreadsheet(),range=book?.getActiveRange();
    if(!book||book.getId()!==config.bookId||!range||range.getSheet().getName()!=='Участники'||range.getRow()<2||range.getNumRows()!==1)throw Error('Выберите одну строку участника в рабочей таблице.');
    range.getSheet().getRange(range.getRow(),4).setValue(active?'да':'нет');SpreadsheetApp.flush();teamInvalidate_();return active?'Доступ включён.':'Доступ отключён.';});
}
function enableTeamParticipant(){return teamSetParticipantActive_(true);}
function disableTeamParticipant(){return teamSetParticipantActive_(false);}
