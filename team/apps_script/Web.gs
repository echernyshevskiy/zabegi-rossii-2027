// Обновлять вместе с Logic.gs, Owner.gs, Join.gs, FastCodec.gs, FastStore.gs и Mayors.gs. Probe.gs сюда НЕ копировать.
var TEAM_SHEETS = {
  people: ['Участники', ['Номер участника', 'Ник', 'Хеш ключа', 'Активен', 'Добавлен', 'Ключ выдан']],
  marks: ['Отметки', ['Номер старта', 'Номер участника', 'Тип', 'Номер дистанции', 'Изменено']],
  journal: ['Журнал', ['Номер запроса', 'Номер участника', 'Номер старта', 'Тип', 'Номер дистанции',
    'Состояние', 'Время', 'Проверка номера', 'Статус', 'Было изменение', 'Состав запроса']],
  points: ['Точки поддержки', ['Номер старта', 'Номер дистанции', 'Где', 'Время работы', 'Что есть', 'Контакт или чат', 'Активна']],
  overview: ['Сводка', ['Показатель', 'Значение']]
};
TEAM_SHEETS.proposals = ['Предложения забегов', ['Номер заявки', 'Отправлено', 'Номер участника', 'Ник',
  'Название забега', 'Город или локация и регион', 'Дата или месяц', 'Ссылка на источник', 'Тип забега',
  'Дистанции и детали', 'Статус', 'Комментарий владельца', 'Состав заявки']];
TEAM_SHEETS.contacts = ['Обращения гостей', ['Номер обращения', 'Отправлено', 'Тема', 'Текст',
  'Ссылка', 'Контакт для ответа', 'Статус', 'Комментарий владельца', 'GitHub', 'Состав обращения', 'Отправитель']];
function teamProps_() { return PropertiesService.getScriptProperties(); }
function teamConfig_() {
  const p = teamProps_();
  const salt = p.getProperty('TEAM_SALT');
  const bookId = p.getProperty('TEAM_SPREADSHEET_ID');
  if (!salt || salt.length < 24 || !bookId) TeamCore.fail('not_configured');
  if (p.getProperty('TEAM_SALT_FINGERPRINT') !== teamHash_(salt, 'salt-check')) TeamCore.fail('not_configured');
  const mode = p.getProperty('TEAM_MODE') || 'test';
  if (!['test', 'live'].includes(mode)) TeamCore.fail('not_configured');
  return { salt, bookId, mode, publicDetails: p.getProperty('TEAM_PUBLIC_SUPPORT_DETAILS') === 'да',
    catalogUrl: p.getProperty('TEAM_CATALOG_URL') || 'https://echernyshevskiy.github.io/zabegi-rossii-2027/races.json' };
}
function teamHash_(key, salt) {
  return Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, salt + ':' + key, Utilities.Charset.UTF_8)
    .map(b => ('0' + ((b + 256) % 256).toString(16)).slice(-2)).join('');
}
function teamBook_(config) { return SpreadsheetApp.openById((config || teamConfig_()).bookId); }
function teamSheet_(book, type) {
  const sheet = book.getSheetByName(TEAM_SHEETS[type][0]);
  if (!sheet) TeamCore.fail('not_configured');
  return sheet;
}
function teamRows_(book, type) {
  const sheet = teamSheet_(book, type);
  const last = sheet.getLastRow();
  return last < 2 ? [] : sheet.getRange(2, 1, last - 1, TEAM_SHEETS[type][1].length).getValues();
}
function teamEnsureRows_(sheet, lastRow) {
  if (lastRow > sheet.getMaxRows()) sheet.insertRowsAfter(sheet.getMaxRows(), Math.max(100, lastRow - sheet.getMaxRows()));
}
function teamPeople_(book) {
  const rows = teamRows_(book, 'people').map((r, i) => ({ row: i + 2, id: r[0], nick: String(r[1]).trim(),
    keyHash: r[2], active: r[3] === 'да', status: r[3] }));
  const seen = new Set();
  for (const p of rows.filter(p => p.id !== '')) {
    if (!TeamCore.id(p.id) || seen.has(p.id)) TeamCore.fail('storage_unavailable');
    seen.add(p.id);
  }
  return rows;
}
function teamMarks_(book) {
  return teamRows_(book, 'marks').map((r, i) => ({ row: i + 2, raceId: r[0], participantId: r[1],
    kind: r[2], distanceId: r[3] === '' ? null : r[3], updatedAt: new Date(r[4]).getTime() })).filter(m => m.raceId !== '');
}
function teamJournal_(book) {
  return teamRows_(book, 'journal').map((r, i) => ({ row: i + 2, requestId: r[0],
    participantId: r[1], raceId: r[2], kind: r[3], distanceId: r[4] === '' ? null : r[4], state: r[5],
    at: new Date(r[6]).getTime(), validation: r[7], status: r[8], changed: r[9] === 'да', fingerprint: r[10] })).filter(j => j.requestId !== '');
}
function teamPoints_(book) {
  const number = value => {
    if (TeamCore.id(value)) return value;
    const match = typeof value === 'string' && value.match(/^([1-9]\d*)(?: · .+)?$/);
    return match && TeamCore.id(Number(match[1])) ? Number(match[1]) : null;
  };
  return teamRows_(book, 'points').map(r => {
    const raceId = number(r[0]), choice = typeof r[1] === 'string' && r[1].match(/^([1-9]\d*) \/ ([1-9]\d*) · .+$/);
    const distanceId = r[1] === '' ? null : choice ? Number(choice[2]) : number(r[1]);
    const valid = raceId && (r[1] === '' || TeamCore.id(distanceId)) && (!choice || Number(choice[1]) === raceId);
    return { raceId, distanceId, place: String(r[2]), hours: String(r[3]), supplies: String(r[4]), contact: String(r[5]), active: Boolean(valid) && r[6] === 'да' };
  });
}
function teamInvalidate_() { teamProps_().setProperty('TEAM_CACHE_VERSION', Utilities.getUuid()); }
function teamPutCache_(key, value, seconds, maxBytes) {
  // Кэш необязателен: сбой или слишком большой ответ не ломает чтение и запись.
  // maxBytes — для крупных значений (каталог): предел CacheService — 100 КБ на значение.
  try {
    const json = JSON.stringify(value);
    const fits = maxBytes ? unescape(encodeURIComponent(json)).length < maxBytes : json.length < 30000;
    if (fits) CacheService.getScriptCache().put(key, json, seconds);
  } catch (_) {}
}
function teamGetCache_(key) {
  try { const value = CacheService.getScriptCache().get(key); return value ? JSON.parse(value) : null; } catch (_) { return null; }
}
function teamTestCatalog_() {
  return { version: 1, races: [{ id: 900001, name: 'Проверка этапа 1 — вымышленный забег',
    distances: [{ id: 11, name: 'Тестовая дистанция А' }, { id: 12, name: 'Тестовая дистанция Б' }] }] };
}
// В кэше только номера: [номер старта, номера дистанций…] на старт. С названиями каталог
// перестал бы помещаться в предел CacheService (100 КБ) примерно после 480 стартов.
function teamPackCatalog_(catalog) { return catalog.races.map(r => [r.id, ...r.distances.map(d => d.id)]); }
function teamUnpackCatalog_(packed) {
  return { version: 1, races: packed.map(([id, ...distances]) =>
    ({ id, name: '', distances: distances.map(d => ({ id: d, name: '' })) })) };
}
// Из кэша названия приходят пустыми: записи отметок нужны только номера.
// fresh — явное действие владельца: скачать каталог сейчас, без часовой паузы между попытками.
// Только такой вызов гарантирует названия (нужны спискам точек поддержки).
function teamCatalog_(config, now, fresh) {
  if (config.mode === 'test') return teamTestCatalog_();
  if (!/^https:\/\/[^\s?#]+\/races\.json$/.test(config.catalogUrl)) TeamCore.fail('not_configured');
  const source = teamHash_(config.catalogUrl, 'catalog');
  const cacheKey = 'catalog-ids:' + source;
  const cached = teamGetCache_(cacheKey);
  if (cached && !fresh) { try { return TeamCore.catalog(teamUnpackCatalog_(cached)); } catch (_) {} }
  const p = teamProps_();
  const last = Number(p.getProperty('TEAM_CATALOG_ATTEMPT_AT'));
  // Время последней попытки долговечно: раннее вытеснение кэша не вызывает повторных загрузок.
  if (!fresh && p.getProperty('TEAM_CATALOG_SOURCE') === source && last && now - last < 3600000) return null;
  p.setProperties({ TEAM_CATALOG_SOURCE: source, TEAM_CATALOG_ATTEMPT_AT: String(now) });
  try {
    const response = UrlFetchApp.fetch(config.catalogUrl, { muteHttpExceptions: true, followRedirects: true });
    if (response.getResponseCode() !== 200) return null;
    const text = response.getContentText();
    if (text.length > 250000) return null;
    const catalog = TeamCore.catalog(JSON.parse(text));
    teamPutCache_(cacheKey, teamPackCatalog_(catalog), 3600, 95000);
    return catalog;
  } catch (_) { return null; }
}
function teamPersistMark_(book, entry, knownMarks) {
  const sheet = teamSheet_(book, 'marks');
  const marks = knownMarks || teamMarks_(book);
  const matches = marks.filter(m => TeamCore.identity(m) === TeamCore.identity(entry)).map(m => m.row);
  if (entry.state === 'поставить') {
    const values = [[entry.raceId, entry.participantId, entry.kind, entry.distanceId || '', new Date(entry.at)]];
    if (matches.length) sheet.getRange(matches[0], 1, 1, 5).setValues(values);
    else {
      const row = sheet.getLastRow() + 1;
      teamEnsureRows_(sheet, row);
      sheet.getRange(row, 1, 1, 5).setValues(values);
    }
    for (const row of matches.slice(1).reverse()) sheet.deleteRow(row);
  } else for (const row of matches.reverse()) sheet.deleteRow(row);
  SpreadsheetApp.flush();
}
function teamFinishEntry_(book, entry, knownMarks) {
  // Версия меняется ДО записи: даже оборванный запрос не оставляет старую сводку действующей.
  // Другой API-запрос не читает промежуточное состояние: общая блокировка ещё удерживается.
  if (entry.changed) {
    teamInvalidate_();
    teamPersistMark_(book, entry, knownMarks);
  }
  teamSheet_(book, 'journal').getRange(entry.row, 9).setValue('готово');
  SpreadsheetApp.flush();
  entry.status = 'готово';
}
function teamRecover_(book, knownJournal) {
  // Сбой между записью отметки и подтверждением журнала восстанавливается до новых операций.
  const p = teamProps_();
  if (!knownJournal && p.getProperty('TEAM_JOURNAL_STATE') === 'clean') return;
  // Отсутствие метки (в том числе после обновления старого скрипта) требует полной проверки.
  const journal = knownJournal || teamJournal_(book);
  const pending = journal.filter(j => j.status === 'ожидает');
  for (const entry of pending) teamFinishEntry_(book, entry);
  if (p.getProperty('TEAM_JOURNAL_STATE') !== 'clean') p.setProperty('TEAM_JOURNAL_STATE', 'clean');
  return journal;
}
function teamSnapshot_(book, people, member, options) {
  const p = teamProps_();
  const config = options && options.config || teamConfig_();
  let marks = options && options.marks;
  const readMarks = () => marks || (marks = teamMarks_(book));
  const version = p.getProperty('TEAM_CACHE_VERSION') || 'initial';
  const key = 'summary:' + (member ? 'members:' : 'public:') + (config.publicDetails ? 'details:' : 'flags:') + version;
  let shared = teamGetCache_(key);
  if (!shared) {
    shared = { ...TeamCore.summary(people, readMarks(), teamPoints_(book), Boolean(member), config.publicDetails),
      updatedAt: new Date().toISOString() };
    teamPutCache_(key, shared, 25);
  }
  const response = { protocol: TeamCore.protocol, ok: true, ...shared, mode: config.mode };
  if (member) {
    response.me = { id: member.id, nick: member.nick };
    response.own = TeamCore.own(readMarks(), member.id);
  }
  return response;
}
function teamLocked_(callback, timing) {
  const lock = LockService.getScriptLock();
  const started = Date.now();
  teamTracePhase_(timing?.traceContext,1);
  const acquired=lock.tryLock(5000);
  if (timing) timing.lockWaitMs = Date.now() - started;
  teamTracePhase_(timing?.traceContext,acquired?2:6);
  if (!acquired) TeamCore.fail('busy');
  try { return callback(); } finally { lock.releaseLock(); }
}
// Числовая трасса только при TEAM_TIMING=да: ни ключей, ни UUID, ни участника/забега.
function teamTraceId_(id) {let n=2166136261;for(const c of id){n=Math.imul(n^c.charCodeAt(0),16777619);}return n>>>0;}
function teamTraceStart_(value) {
  if(teamProps_().getProperty('TEAM_TIMING')!=='да'||!value||typeof value.requestId!=='string'||
    !/^[a-zA-Z0-9-]{16,80}$/.test(value.requestId))return null;
  const stamp=teamRequestTime_(value.requestId),trace={id:teamTraceId_(value.requestId),at:stamp===null?-1:Math.floor(stamp/1000),started:Date.now()};
  teamTracePhase_(trace,0);return trace;
}
function teamTracePhase_(trace,phase) {
  if(!trace)return;
  trace.phase=phase;if(![4,5].includes(phase))trace.workPhase=phase;
  try{console.log(JSON.stringify({teamTrace:1,trace:trace.id,traceAt:trace.at,receivedAt:Math.floor(trace.started/1000),
    phase,ms:Date.now()-trace.started,lockWaitMs:trace.timing?.lockWaitMs??-1,historyHit:trace.timing?.historyHit??-1}));}catch{}
}
function teamTraceReply_(trace,data) {
  if(!trace)return data;
  const timing=trace.timing||{},steps=trace.steps||{};
  return {...data,timing:{serverMs:Date.now()-trace.started,lockWaitMs:timing.lockWaitMs??-1,
    historyHit:timing.historyHit??-1,serverPhase:trace.workPhase??trace.phase,trace:trace.id,traceAt:trace.at,steps}};
}

function teamReply_(data) {
  return ContentService.createTextOutput(JSON.stringify(data)).setMimeType(ContentService.MimeType.JSON);
}
function teamError_(error) {
  const code = error && Object.prototype.hasOwnProperty.call(TeamCore.messages, error.code) ? error.code : 'storage_unavailable';
  return { protocol: TeamCore.protocol, ok: false, error: code, message: TeamCore.messages[code], storageProtocol: 'fast-properties-v1' };
}
function teamTiming_(trace) {
  const enabled = teamProps_().getProperty('TEAM_TIMING') === 'да';
  const started = Date.now(), steps = {};
  const timing = { lockWaitMs: 0 };
  if(trace){trace.timing=timing;trace.steps=steps;timing.traceContext=trace;}
  function measure(name, callback) {
    if (!enabled) return callback();
    const before = Date.now();
    try { return callback(); } finally { steps[name] = (steps[name] || 0) + Date.now() - before; }
  }
  function finish(data) {
    // Только длительности, без ключей, ников, номеров участников и содержимого запросов.
    if (enabled) data.timing = { serverMs: Date.now() - started, lockWaitMs: timing.lockWaitMs, historyHit:timing.historyHit??-1, steps };
    return data;
  }
  return { measure, finish, timing };
}
function teamReadSheet_(key) {
  const t = teamTiming_();
  return teamLocked_(function () {
    const config = t.measure('config', teamConfig_);
    const book = t.measure('open', () => teamBook_(config));
    t.measure('recovery', () => teamRecover_(book));
    const people = t.measure('people', () => teamPeople_(book));
    if (key && (typeof key !== 'string' || !/^[a-f0-9]{64}$/.test(key))) TeamCore.fail('invalid_key');
    const member = key ? TeamCore.authenticate(people, teamHash_(key, config.salt), true) : null;
    const pending = member && member.status === 'ожидает';
    const result = t.measure('snapshot', () => teamSnapshot_(book, people, pending ? null : member, { config }));
    if (pending) { result.me = { id: member.id, nick: member.nick, status: 'pending' }; result.own = []; }
    return t.finish(result);
  }, t.timing);
}
function doGet(e) {
  // Список мэров для сайта (Mayors.gs): без ключа и без блокировки записи отметок.
  try { return teamReply_(e?.parameter?.read === 'mayors' ? teamMayorsFeed_() :
    e?.parameter?.action === 'contact' ? teamContactTicket_(e.parameter) : teamRead_(e && e.parameter && e.parameter.key)); }
  catch (error) { return teamReply_(teamError_(error)); }
}
function teamWriteSheet_(value,trace) {
  const request = TeamCore.request(value);
  const t = teamTiming_(trace);
  return teamLocked_(function () {
    const now = Date.now();
    const config = t.measure('config', teamConfig_);
    const book = t.measure('open', () => teamBook_(config));
    const journal = t.measure('journal', () => teamJournal_(book));
    t.measure('recovery', () => teamRecover_(book, journal));
    const people = t.measure('people', () => teamPeople_(book));
    const member = TeamCore.authenticate(people, teamHash_(value.key, config.salt));
    // Повтор не требует сети и не расходует лимит.
    if(teamRequestTime_(request.requestId)!==null)teamRequestFresh_(request,now,null);
    const seen = journal.some(j => j.participantId === member.id && j.requestId === request.requestId);
    const catalog = seen ? null : t.measure('catalog', () => teamCatalog_(config, now));
    const marks = t.measure('marks', () => teamMarks_(book));
    const planned = TeamCore.plan(request, member, marks, journal, catalog, now);
    const entry = planned.entry;
    if (!planned.duplicate) {
      const sheet = teamSheet_(book, 'journal');
      entry.row = sheet.getLastRow() + 1;
      teamEnsureRows_(sheet, entry.row);
      // Долговечная метка ДО первой записи. CacheService для восстановления не используется.
      teamProps_().setProperty('TEAM_JOURNAL_STATE', 'check');
      t.measure('persist', () => {
        sheet.getRange(entry.row, 1, 1, 11).setValues([[entry.requestId, entry.participantId, entry.raceId,
          entry.kind, entry.distanceId || '', entry.state, new Date(entry.at), entry.validation,
          'ожидает', entry.changed ? 'да' : 'нет', entry.fingerprint]]);
        SpreadsheetApp.flush();
        teamFinishEntry_(book, entry, marks);
        teamProps_().setProperty('TEAM_JOURNAL_STATE', 'clean');
      });
    }
    return t.finish({ ...t.measure('snapshot', () => teamSnapshot_(book, people, member,
      { config, marks: planned.duplicate || !entry.changed ? marks : undefined })), receipt: { requestId: entry.requestId,
      duplicate: planned.duplicate, changed: entry.changed, raceId: entry.raceId, kind: entry.kind,
      distanceId: entry.distanceId, state: entry.state, validation: entry.validation } });
  }, t.timing);
}
function doPost(e) {
  let trace=null;
  try {
    if (!e || !e.postData || typeof e.postData.contents !== 'string' || e.postData.contents.length > 8192) TeamCore.fail('invalid_request');
    let body;
    try { body = JSON.parse(e.postData.contents); } catch (_) { TeamCore.fail('invalid_request'); }
    if ((!body || !['proposal','contact'].includes(body.action)) && e.postData.contents.length > 4096) TeamCore.fail('invalid_request');
    if(!body?.action)trace=teamTraceStart_(body);
    const result=body && body.action === 'join' ? teamJoin_(body) :
      body && body.action === 'wake' ? teamWake_(body) :
      body && body.action === 'contact' ? teamSubmitContact_(body) :
      body && body.action === 'proposal' ? teamSubmitProposal_(body) : teamWrite_(body,trace);
    teamTracePhase_(trace,4);return teamReply_(teamTraceReply_(trace,result));
  } catch (error) { teamTracePhase_(trace,5);return teamReply_(teamTraceReply_(trace,teamError_(error))); }
}
function teamProposalRequest_(value) {
  const allowed = ['protocol', 'key', 'requestId', 'action', 'data'];
  if (!value || Object.keys(value).some(k => !allowed.includes(k)) || value.protocol !== TeamCore.protocol ||
    value.action !== 'proposal' || typeof value.key !== 'string' || !/^[a-f0-9]{64}$/.test(value.key) ||
    typeof value.requestId !== 'string' || !/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(value.requestId)) TeamCore.fail('invalid_request');
  const data = value.data, fields = { name: 150, place: 200, date: 80, source: 1000, type: 30, details: 1200 };
  if (!data || Array.isArray(data) || typeof data !== 'object' || Object.keys(data).some(k => !Object.prototype.hasOwnProperty.call(fields, k))) TeamCore.fail('invalid_request');
  const clean = {};
  for (const [name, max] of Object.entries(fields)) {
    if (data[name] !== undefined && typeof data[name] !== 'string') TeamCore.fail('invalid_proposal');
    const text = (data[name] || '').trim();
    if (text.length > max || /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(text)) TeamCore.fail('invalid_proposal');
    clean[name] = text;
  }
  if (!clean.name || !clean.place || !clean.date || !clean.source || !clean.date.includes('2027') ||
    !/^https?:\/\/[^\s/?#@<>]+(?:[/?#][^\s<>]*)?$/.test(clean.source) ||
    !['Уточняется', 'Асфальт', 'Сититрейл', 'Горный трейл', 'Трейл'].includes(clean.type)) TeamCore.fail('invalid_proposal');
  return { requestId: value.requestId, data: clean };
}
function teamSubmitProposal_(value) {
  const request = teamProposalRequest_(value);
  return teamLocked_(function () {
    const config = teamConfig_(), book = teamBook_(config);
    const member = TeamCore.authenticate(teamPeople_(book), teamHash_(value.key, config.salt));
    const sheet = book.getSheetByName(TEAM_SHEETS.proposals[0]);
    if (!sheet) TeamCore.fail('proposals_not_configured');
    const rows = teamRows_(book, 'proposals'), fingerprint = teamHash_(JSON.stringify(request.data), 'proposal');
    const previous = rows.find(row => row[0] === request.requestId && row[2] === member.id);
    if (previous) {
      if (previous[12] !== fingerprint) TeamCore.fail('request_conflict');
      return { protocol: TeamCore.protocol, ok: true, proposal: { requestId: request.requestId, duplicate: true } };
    }
    const now = Date.now();
    if (rows.filter(row => row[2] === member.id && now - new Date(row[1]).getTime() < 3600000 && now >= new Date(row[1]).getTime()).length >= 10) TeamCore.fail('proposal_limit');
    // Все внешние строки записываем как текст: '=…' не превращается в формулу Sheets.
    const literal = text => "'" + text;
    const d = request.data, row = sheet.getLastRow() + 1;
    teamEnsureRows_(sheet, row);
    sheet.getRange(row, 1, 1, 13).setValues([[request.requestId, new Date(now), member.id, literal(member.nick),
      literal(d.name), literal(d.place), literal(d.date), literal(d.source), literal(d.type), literal(d.details),
      'Новое', '', fingerprint]]);
    SpreadsheetApp.flush();
    return { protocol: TeamCore.protocol, ok: true, proposal: { requestId: request.requestId, duplicate: false } };
  });
}
function onEdit(e) {
  if (e && e.range && ['Участники', 'Точки поддержки'].includes(e.range.getSheet().getName())) teamInvalidate_();
}

function teamRead_(key) {
  if(teamStoreMode_()==='fast')return {...teamFastRead_(key),store:'fast',storageProtocol:'fast-properties-v1'};
  teamGuardSheet_();return {...teamReadSheet_(key),store:'sheet',storageProtocol:'fast-properties-v1'};
}
function teamWrite_(value,trace) {
  if(teamStoreMode_()==='fast')return {...teamFastWrite_(value,trace),store:'fast',storageProtocol:'fast-properties-v1'};
  teamGuardSheet_();return {...teamWriteSheet_(value,trace),store:'sheet',storageProtocol:'fast-properties-v1'};
}
