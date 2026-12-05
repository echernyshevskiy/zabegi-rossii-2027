const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const crypto = require('node:crypto');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../apps_script/Probe.gs'), 'utf8');

function fixture() {
  let row = [0, false, 0, 'initial'];
  let writes = 0;
  let releases = 0;
  let allowed = true;
  let broken = false;
  let testKey = crypto.randomUUID();
  const props = { PROBE_KEY_ONCE: testKey };
  const sheet = {
    appendRow(values) { if (values[0] === 0) row = values; },
    setFrozenRows() {},
    getRange() { return {
      getValues() { if (broken) throw new Error('private spreadsheet id'); return [[...row]]; },
      setValues(values) { writes++; row = [...values[0]]; }
    }; }
  };
  let exists = false;
  const book = { getId: () => 'test-book', getSheetByName: () => exists ? sheet : null,
    insertSheet() { exists = true; return sheet; } };
  const properties = { getProperty: key => props[key], setProperties: values => Object.assign(props, values),
    deleteProperty: key => { delete props[key]; } };
  const ctx = vm.createContext({
    PropertiesService: { getScriptProperties: () => properties },
    SpreadsheetApp: { getActiveSpreadsheet: () => book, openById: () => book,
      getUi() { throw new Error('Cannot call SpreadsheetApp.getUi() from this context.'); }, flush() {} },
    Utilities: { getUuid: () => crypto.randomUUID(), DigestAlgorithm: { SHA_256: 'sha256' },
      Charset: { UTF_8: 'utf8' }, computeDigest: (_, value) => [...crypto.createHash('sha256').update(value).digest()] },
    ContentService: { MimeType: { JSON: 'application/json' }, createTextOutput: text => ({
      text, setMimeType() { return this; }
    }) },
    LockService: { getScriptLock: () => ({ tryLock: () => allowed, releaseLock() { releases++; } }) }
  });
  vm.runInContext(source, ctx);
  ctx.setupProbe();
  const reply = output => JSON.parse(output.text);
  return {
    ctx, props, get key() { return testKey; }, get row() { return row; },
    rotate() { testKey = crypto.randomUUID(); props.PROBE_KEY_ONCE = testKey; ctx.setupProbe(); },
    get writes() { return writes; }, get releases() { return releases; },
    busy() { allowed = false; }, breakSheet() { broken = true; },
    read: () => reply(ctx.doGet()),
    post(marked, overrides = {}) {
      return reply(ctx.doPost({ postData: { contents: JSON.stringify({
        protocol: 'team-probe-v1', key: testKey, raceId: 0, marked,
        requestId: 'same-request-id-12345', ...overrides
      }) } }));
    }, raw: contents => reply(ctx.doPost({ postData: { contents } }))
  };
}

test('постановка, повтор и снятие подтверждаются независимым чтением таблицы', () => {
  const f = fixture();
  assert.equal(f.read().summary.count, 0);
  assert.equal(f.post(true).summary.marked, true);
  assert.equal(f.read().summary.count, 1);
  assert.equal(f.post(true).summary.revision, 1);
  assert.equal(f.writes, 1);
  assert.equal(f.post(false).summary.marked, false);
  assert.equal(f.read().summary.count, 0);
  assert.equal(f.post(false).summary.revision, 2);
  assert.equal(f.writes, 2);
  assert.equal(f.releases, 4);
});
test('ключ хранится только в виде хеша; перевыпуск отзывает старый ключ, сохраняет отметку', () => {
  const f = fixture();
  const oldKey = f.key;
  assert.equal(JSON.stringify(f.props).includes(oldKey), false);
  assert.equal(JSON.stringify(f.row).includes(oldKey), false);
  f.post(true);
  f.rotate();
  assert.notEqual(f.key, oldKey);
  assert.equal(f.post(false, { key: oldKey }).error, 'invalid_key');
  assert.equal(f.read().summary.marked, true);
  assert.equal(f.post(false).ok, true);
});
test('подготовка без окон удаляет исходный ключ; повтор без нового ключа сохраняет доступ', () => {
  const f = fixture();
  assert.equal(f.props.PROBE_KEY_ONCE, undefined);
  const hash = f.props.PROBE_KEY_HASH;
  f.ctx.setupProbe();
  assert.equal(f.props.PROBE_KEY_HASH, hash);
  assert.equal(f.post(true).ok, true);
});
test('отсутствующий или слишком короткий новый ключ не затирает рабочие настройки', () => {
  const f = fixture();
  const hash = f.props.PROBE_KEY_HASH;
  f.props.PROBE_KEY_ONCE = 'short';
  assert.throws(() => f.ctx.setupProbe(), /24–200/);
  assert.equal(f.props.PROBE_KEY_HASH, hash);
  delete f.props.PROBE_KEY_ONCE;
  delete f.props.PROBE_KEY_HASH;
  assert.throws(() => f.ctx.setupProbe(), /PROBE_KEY_ONCE/);
});
test('неверный ключ и неверные запросы не меняют таблицу', () => {
  const f = fixture();
  assert.equal(f.post(true, { key: 'wrong' }).error, 'invalid_key');
  for (const change of [{ raceId: 1 }, { marked: 'true' }, { protocol: 'other' }, { requestId: '' }]) {
    assert.equal(f.post(true, change).error, 'invalid_request');
  }
  for (const raw of ['{', 'null', '[]', 'x'.repeat(2049)]) assert.equal(f.raw(raw).error, 'invalid_request');
  assert.equal(f.writes, 0);
});
test('занятая блокировка не допускает запись', () => {
  const f = fixture(); f.busy();
  assert.equal(f.post(true).error, 'busy');
  assert.equal(f.writes, 0);
  assert.equal(f.releases, 0);
});
test('ошибка таблицы возвращается без внутренностей; блокировка освобождается', () => {
  const f = fixture(); f.breakSheet();
  assert.deepEqual(f.read(), { protocol: 'team-probe-v1', ok: false, error: 'storage_unavailable' });
  assert.equal(f.post(true).error, 'storage_unavailable');
  assert.equal(f.releases, 1);
});
