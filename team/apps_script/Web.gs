// Добавлять в рабочий проект вместе с Logic.gs и Owner.gs. Probe.gs сюда НЕ копировать.
var TEAM_SHEETS = {
  people: ['Участники', ['Номер участника', 'Ник', 'Хеш ключа', 'Активен', 'Добавлен', 'Ключ выдан']],
  marks: ['Отметки', ['Номер старта', 'Номер участника', 'Тип', 'Номер дистанции', 'Изменено']],
  journal: ['Журнал', ['Номер запроса', 'Номер участника', 'Номер старта', 'Тип', 'Номер дистанции',
    'Состояние', 'Время', 'Проверка номера', 'Статус', 'Было изменение', 'Состав запроса']],
  points: ['Точки поддержки', ['Номер старта', 'Номер дистанции', 'Где', 'Время работы', 'Что есть', 'Контакт или чат', 'Активна']],
  overview: ['Сводка', ['Показатель', 'Значение']]
};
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
function teamBook_() { return SpreadsheetApp.openById(teamConfig_().bookId); }
function teamSheet_(book, type) {
  const sheet = book.getSheetByName(TEAM_SHEETS[type][0]);
  if (!sheet) TeamCore.fail('not_configured');
  return sheet;
}
function teamRows_(book, type) {
  const sheet = teamSheet_(book, type);
  return sheet.getLastRow() < 2 ? [] : sheet.getRange(2, 1, sheet.getLastRow() - 1, TEAM_SHEETS[type][1].length).getValues();
}
function teamEnsureRows_(sheet, lastRow) {
  if (lastRow > sheet.getMaxRows()) sheet.insertRowsAfter(sheet.getMaxRows(), Math.max(100, lastRow - sheet.getMaxRows()));
}
function teamPeople_(book) {
  const rows = teamRows_(book, 'people').map((r, i) => ({ row: i + 2, id: r[0], nick: String(r[1]).trim(),
    keyHash: r[2], active: r[3] === 'да' }));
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
  return teamRows_(book, 'points').map(r => ({ raceId: r[0], distanceId: r[1] === '' ? null : r[1],
    place: String(r[2]), hours: String(r[3]), supplies: String(r[4]), contact: String(r[5]), active: r[6] === 'да' }));
}
function teamInvalidate_() { teamProps_().setProperty('TEAM_CACHE_VERSION', Utilities.getUuid()); }
function teamPutCache_(key, value, seconds) {
  // Кэш необязателен: сбой или слишком большой ответ не ломает чтение и запись.
  try { const json = JSON.stringify(value); if (json.length < 30000) CacheService.getScriptCache().put(key, json, seconds); } catch (_) {}
}
function teamGetCache_(key) {
  try { const value = CacheService.getScriptCache().get(key); return value ? JSON.parse(value) : null; } catch (_) { return null; }
}
function teamTestCatalog_() {
  return { version: 1, races: [{ id: 900001, name: 'Проверка этапа 1 — вымышленный забег',
    distances: [{ id: 11, name: 'Тестовая дистанция А' }, { id: 12, name: 'Тестовая дистанция Б' }] }] };
}
function teamCatalog_(config, now) {
  if (config.mode === 'test') return teamTestCatalog_();
  if (!/^https:\/\/[^\s?#]+\/races\.json$/.test(config.catalogUrl)) TeamCore.fail('not_configured');
  const source = teamHash_(config.catalogUrl, 'catalog');
  const cacheKey = 'catalog:' + source;
  const cached = teamGetCache_(cacheKey);
  if (cached) { try { return TeamCore.catalog(cached); } catch (_) {} }
  const p = teamProps_();
  const last = Number(p.getProperty('TEAM_CATALOG_ATTEMPT_AT'));
  // Время последней попытки долговечно: раннее вытеснение кэша не вызывает повторных загрузок.
  if (p.getProperty('TEAM_CATALOG_SOURCE') === source && last && now - last < 3600000) return null;
  p.setProperties({ TEAM_CATALOG_SOURCE: source, TEAM_CATALOG_ATTEMPT_AT: String(now) });
  try {
    const response = UrlFetchApp.fetch(config.catalogUrl, { muteHttpExceptions: true, followRedirects: true });
    if (response.getResponseCode() !== 200) return null;
    const text = response.getContentText();
    if (text.length > 250000) return null;
    const catalog = TeamCore.catalog(JSON.parse(text));
    teamPutCache_(cacheKey, catalog, 3600);
    return catalog;
  } catch (_) { return null; }
}
function teamPersistMark_(book, entry) {
  const sheet = teamSheet_(book, 'marks');
  const marks = teamMarks_(book);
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
function teamFinishEntry_(book, entry) {
  teamInvalidate_();
  if (entry.changed) teamPersistMark_(book, entry);
  teamSheet_(book, 'journal').getRange(entry.row, 9).setValue('готово');
  SpreadsheetApp.flush();
  teamInvalidate_();
}
function teamRecover_(book) {
  // Сбой между записью отметки и подтверждением журнала восстанавливается до новых операций.
  const pending = teamJournal_(book).filter(j => j.status === 'ожидает');
  for (const entry of pending) teamFinishEntry_(book, entry);
}
function teamSnapshot_(book, people, member) {
  const p = teamProps_();
  const config = teamConfig_();
  const version = p.getProperty('TEAM_CACHE_VERSION') || 'initial';
  const key = 'summary:' + (member ? 'members:' : 'public:') + (config.publicDetails ? 'details:' : 'flags:') + version;
  let shared = teamGetCache_(key);
  if (!shared) {
    shared = { ...TeamCore.summary(people, teamMarks_(book), teamPoints_(book), Boolean(member), config.publicDetails),
      updatedAt: new Date().toISOString() };
    teamPutCache_(key, shared, 25);
  }
  const response = { protocol: TeamCore.protocol, ok: true, ...shared, mode: config.mode };
  if (member) {
    response.me = { id: member.id, nick: member.nick };
    response.own = TeamCore.own(teamMarks_(book), member.id);
  }
  return response;
}
function teamLocked_(callback) {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) TeamCore.fail('busy');
  try { return callback(); } finally { lock.releaseLock(); }
}
function teamReply_(data) {
  return ContentService.createTextOutput(JSON.stringify(data)).setMimeType(ContentService.MimeType.JSON);
}
function teamError_(error) {
  const code = error && Object.prototype.hasOwnProperty.call(TeamCore.messages, error.code) ? error.code : 'storage_unavailable';
  return { protocol: TeamCore.protocol, ok: false, error: code, message: TeamCore.messages[code] };
}
function teamRead_(key) {
  return teamLocked_(function () {
    const config = teamConfig_();
    const book = teamBook_();
    teamRecover_(book);
    const people = teamPeople_(book);
    if (key && (typeof key !== 'string' || !/^[a-f0-9]{64}$/.test(key))) TeamCore.fail('invalid_key');
    const member = key ? TeamCore.authenticate(people, teamHash_(key, config.salt)) : null;
    return teamSnapshot_(book, people, member);
  });
}
function doGet(e) {
  try { return teamReply_(teamRead_(e && e.parameter && e.parameter.key)); }
  catch (error) { return teamReply_(teamError_(error)); }
}
function teamWrite_(value) {
  const request = TeamCore.request(value);
  return teamLocked_(function () {
    const now = Date.now();
    const config = teamConfig_();
    const book = teamBook_();
    teamRecover_(book);
    const people = teamPeople_(book);
    const member = TeamCore.authenticate(people, teamHash_(value.key, config.salt));
    const journal = teamJournal_(book);
    // Повтор не требует сети и не расходует лимит.
    const seen = journal.some(j => j.participantId === member.id && j.requestId === request.requestId);
    const catalog = seen ? null : teamCatalog_(config, now);
    const planned = TeamCore.plan(request, member, teamMarks_(book), journal, catalog, now);
    const entry = planned.entry;
    if (!planned.duplicate) {
      const sheet = teamSheet_(book, 'journal');
      entry.row = sheet.getLastRow() + 1;
      teamEnsureRows_(sheet, entry.row);
      sheet.getRange(entry.row, 1, 1, 11).setValues([[entry.requestId, entry.participantId, entry.raceId,
        entry.kind, entry.distanceId || '', entry.state, new Date(entry.at), entry.validation,
        'ожидает', entry.changed ? 'да' : 'нет', entry.fingerprint]]);
      SpreadsheetApp.flush();
      teamFinishEntry_(book, entry);
    }
    return { ...teamSnapshot_(book, people, member), receipt: { requestId: entry.requestId,
      duplicate: planned.duplicate, changed: entry.changed, raceId: entry.raceId, kind: entry.kind,
      distanceId: entry.distanceId, state: entry.state, validation: entry.validation } };
  });
}
function doPost(e) {
  try {
    if (!e || !e.postData || typeof e.postData.contents !== 'string' || e.postData.contents.length > 4096) TeamCore.fail('invalid_request');
    let body;
    try { body = JSON.parse(e.postData.contents); } catch (_) { TeamCore.fail('invalid_request'); }
    return teamReply_(teamWrite_(body));
  } catch (error) { return teamReply_(teamError_(error)); }
}
function onEdit(e) {
  if (e && e.range && ['Участники', 'Точки поддержки'].includes(e.range.getSheet().getName())) teamInvalidate_();
}
