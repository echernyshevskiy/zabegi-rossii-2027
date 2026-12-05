// Только этап 0. Отдельная тестовая таблица, один тестовый забег (0).
const PROBE_PROTOCOL = 'team-probe-v1';
const PROBE_SHEET = 'Проверка связи';

function setupProbe() {
  const props = PropertiesService.getScriptProperties();
  const key = props.getProperty('PROBE_KEY_ONCE');
  if (key !== null && key !== undefined &&
      (key.length < 24 || key.length > 200 || key !== key.trim())) {
    throw new Error('PROBE_KEY_ONCE: задайте тестовый ключ длиной 24–200 символов без пробелов по краям.');
  }
  if (!key && (!props.getProperty('PROBE_KEY_HASH') || !props.getProperty('PROBE_SALT'))) {
    throw new Error('В настройках проекта добавьте свойство PROBE_KEY_ONCE с новым тестовым ключом. Сохраните ключ у себя.');
  }
  const book = SpreadsheetApp.getActiveSpreadsheet();
  if (!book) throw new Error('Откройте скрипт из тестовой Google-таблицы.');
  let sheet = book.getSheetByName(PROBE_SHEET);
  if (!sheet) {
    sheet = book.insertSheet(PROBE_SHEET);
    sheet.appendRow(['Номер тестового старта', 'Отметка стоит', 'Версия', 'Изменено']);
    sheet.appendRow([0, false, 0, new Date().toISOString()]);
    sheet.setFrozenRows(1);
  }
  const settings = { PROBE_SPREADSHEET_ID: book.getId() };
  if (key) {
    const salt = Utilities.getUuid();
    settings.PROBE_SALT = salt;
    settings.PROBE_KEY_HASH = probeHash(key, salt);
  }
  props.setProperties(settings);
  props.deleteProperty('PROBE_KEY_ONCE');
  // Без окон таблицы и без вывода ключа в журнал выполнения.
  return 'Подготовка завершена. Исходный ключ удалён из свойств; используйте сохранённую у себя копию.';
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
