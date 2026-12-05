// Только этап 0. Отдельная тестовая таблица, один тестовый забег (0).
const PROBE_PROTOCOL = 'team-probe-v1';
const PROBE_SHEET = 'Проверка связи';

function setupProbe() {
  const book = SpreadsheetApp.getActiveSpreadsheet();
  if (!book) throw new Error('Откройте скрипт из тестовой Google-таблицы.');
  let sheet = book.getSheetByName(PROBE_SHEET);
  if (!sheet) {
    sheet = book.insertSheet(PROBE_SHEET);
    sheet.appendRow(['Номер тестового старта', 'Отметка стоит', 'Версия', 'Изменено']);
    sheet.appendRow([0, false, 0, new Date().toISOString()]);
    sheet.setFrozenRows(1);
  }
  const key = Utilities.getUuid() + Utilities.getUuid();
  const salt = Utilities.getUuid();
  PropertiesService.getScriptProperties().setProperties({
    PROBE_SPREADSHEET_ID: book.getId(),
    PROBE_SALT: salt,
    PROBE_KEY_HASH: probeHash(key, salt)
  });
  SpreadsheetApp.getUi().alert('Тестовый ключ — скопируйте один раз', key,
    SpreadsheetApp.getUi().ButtonSet.OK);
}

function probeHash(key, salt) {
  return Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, salt + ':' + key,
    Utilities.Charset.UTF_8).map(b => ('0' + ((b + 256) % 256).toString(16)).slice(-2)).join('');
}

function probeSheet() {
  const id = PropertiesService.getScriptProperties().getProperty('PROBE_SPREADSHEET_ID');
  if (!id) throw new Error('not_configured');
  const sheet = SpreadsheetApp.openById(id).getSheetByName(PROBE_SHEET);
  if (!sheet) throw new Error('not_configured');
  return sheet;
}

function probeSummary(sheet) {
  const row = sheet.getRange(2, 1, 1, 4).getValues()[0];
  if (row[0] !== 0 || typeof row[1] !== 'boolean' || !Number.isInteger(row[2])) {
    throw new Error('invalid_sheet');
  }
  return { raceId: 0, marked: row[1], count: row[1] ? 1 : 0,
    revision: row[2], updatedAt: row[3] };
}

function probeReply(data) {
  return ContentService.createTextOutput(JSON.stringify({ protocol: PROBE_PROTOCOL, ...data }))
    .setMimeType(ContentService.MimeType.JSON);
}

function doGet() {
  try {
    return probeReply({ ok: true, summary: probeSummary(probeSheet()) });
  } catch (_) {
    return probeReply({ ok: false, error: 'storage_unavailable' });
  }
}

function doPost(e) {
  let lock;
  let acquired = false;
  try {
    const body = e && e.postData && e.postData.contents;
    if (typeof body !== 'string' || body.length > 2048) {
      return probeReply({ ok: false, error: 'invalid_request' });
    }
    let request;
    try { request = JSON.parse(body); } catch (_) {
      return probeReply({ ok: false, error: 'invalid_request' });
    }
    if (!request || request.protocol !== PROBE_PROTOCOL || request.raceId !== 0 ||
        typeof request.marked !== 'boolean' || typeof request.key !== 'string' ||
        request.key.length > 200 || typeof request.requestId !== 'string' ||
        !/^[a-zA-Z0-9-]{16,80}$/.test(request.requestId)) {
      return probeReply({ ok: false, error: 'invalid_request' });
    }
    const props = PropertiesService.getScriptProperties();
    const salt = props.getProperty('PROBE_SALT');
    const hash = props.getProperty('PROBE_KEY_HASH');
    if (!salt || !hash || probeHash(request.key, salt) !== hash) {
      return probeReply({ ok: false, error: 'invalid_key' });
    }
    lock = LockService.getScriptLock();
    acquired = lock.tryLock(5000);
    if (!acquired) return probeReply({ ok: false, error: 'busy' });
    const sheet = probeSheet();
    const before = probeSummary(sheet);
    if (before.marked !== request.marked) {
      sheet.getRange(2, 1, 1, 4).setValues([
        [0, request.marked, before.revision + 1, new Date().toISOString()]
      ]);
      SpreadsheetApp.flush();
    }
    return probeReply({ ok: true, requestId: request.requestId, summary: probeSummary(sheet) });
  } catch (_) {
    return probeReply({ ok: false, error: 'storage_unavailable' });
  } finally {
    if (acquired) lock.releaseLock();
  }
}
