const { test } = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const { harness } = require('./team-harness.cjs');

test('проверка запроса: типы, состояние, номера, ключ, подмена участника и лишние поля', () => {
  const h = harness(); const key = h.add(1);
  const invalid = [null, [], {}, h.make(key, { participantId: 2 }), h.make(key, { raceId: '900001' }),
    h.make(key, { raceId: 0 }), h.make(key, { raceId: -1 }), h.make(key, { raceId: Number.MAX_SAFE_INTEGER + 1 }),
    h.make(key, { protocol: 'team-probe-v1' }), h.make(key, { key: '' }), h.make(key, { state: 'переключить' }),
    h.make(key, { kind: 'точка поддержки' }), h.make(key, { requestId: 'short' }),
    h.make(key, { distanceId: 11 }), h.make(key, { kind: 'купил' }), h.make(key, { kind: 'купил', distanceId: '11' })];
  for (const body of invalid) assert.equal(h.post(body).error, 'invalid_request', JSON.stringify(body));
  assert.equal(h.ctx.teamMarks_(h.book).length, 0);
});
test('тестовый каталог отклоняет чужой старт и дистанцию другого старта', () => {
  const h = harness(); const key = h.add(1);
  assert.equal(h.post(h.make(key, { raceId: 900002 })).error, 'invalid_race');
  assert.equal(h.post(h.make(key, { kind: 'купил', distanceId: 99 })).error, 'invalid_distance');
  assert.equal(h.post(h.make(key, { kind: 'купил', distanceId: 11 })).ok, true);
  assert.throws(() => h.core.catalog({ version: 1, races: [{ id: 1, name: 'a', distances: [{ id: 1, name: 'a' }, { id: 1, name: 'b' }] }] }));
});
test('ключ определяет владельца: участник не может снять чужую отметку', () => {
  const h = harness(); const a = h.add(1); const b = h.add(2);
  h.post(h.make(a));
  assert.equal(h.post(h.make(b, { state: 'снять' })).ok, true);
  assert.equal(h.read(a).own.length, 1);
  assert.equal(h.read(b).own.length, 0);
  assert.equal(h.post(h.make('f'.repeat(64))).error, 'invalid_key');
  assert.equal(h.read('f'.repeat(64)).error, 'invalid_key');
});
test('повторы поставить и снять не плодят строки журнала и не отменяют более новую правку', () => {
  const h = harness(); const key = h.add(1);
  const set = h.make(key); const remove = h.make(key, { state: 'снять' });
  assert.equal(h.post(set).receipt.duplicate, false);
  assert.equal(h.post(set).receipt.duplicate, true);
  assert.equal(h.ctx.teamMarks_(h.book).length, 1);
  assert.equal(h.ctx.teamJournal_(h.book).length, 1);
  h.post(remove); h.post(remove);
  assert.equal(h.post(set).receipt.duplicate, true);
  assert.equal(h.read(key).own.length, 0);
  assert.equal(h.ctx.teamJournal_(h.book).length, 2);
  assert.equal(h.post({ ...set, state: 'снять' }).error, 'request_conflict');
});
test('новые запросы того же состояния — без дубликатов; одинаковый requestId разных участников независим', () => {
  const h = harness(); const a = h.add(1); const b = h.add(2); const body = h.make(a);
  h.post(body); h.post(h.make(a));
  assert.equal(h.ctx.teamMarks_(h.book).length, 1);
  assert.equal(h.post({ ...body, key: b }).ok, true);
  assert.equal(h.ctx.teamMarks_(h.book).length, 2);
});
test('лимит: 60 уникальных запросов в скользящую минуту; повторы бесплатны, другой участник независим', () => {
  const h = harness(); const a = h.add(1); const b = h.add(2); const first = h.make(a);
  h.post(first);
  for (let i = 1; i < 60; i++) assert.equal(h.post(h.make(a)).ok, true);
  assert.equal(h.post(h.make(a)).error, 'rate_limit');
  assert.equal(h.post(first).receipt.duplicate, true);
  assert.equal(h.post(h.make(b)).ok, true);
  h.state.now += 60000;
  assert.equal(h.post(h.make(a)).ok, true);
});
test('покупка исключает из Хотят; несколько дистанций дают одного бегущего; снятие возвращает в Хотят', () => {
  const h = harness(); const a = h.add(1, 'УникальныйНикА'); const b = h.add(2, 'УникальныйНикБ');
  h.post(h.make(a)); h.post(h.make(b));
  h.post(h.make(a, { kind: 'купил', distanceId: 11 }));
  h.post(h.make(a, { kind: 'купил', distanceId: 12 }));
  let race = h.read(a).races[900001];
  assert.deepEqual(race.want.members, [{ id: 2, nick: 'УникальныйНикБ' }]);
  assert.equal(race.run.count, 1);
  assert.equal(race.distances[11].count, 1); assert.equal(race.distances[12].count, 1);
  h.post(h.make(a, { kind: 'купил', distanceId: 11, state: 'снять' }));
  assert.equal(h.read(a).races[900001].run.count, 1);
  h.post(h.make(a, { kind: 'купил', distanceId: 12, state: 'снять' }));
  race = h.read(a).races[900001];
  assert.equal(race.want.count, 2); assert.equal(race.run.count, 0);
});
test('гость не получает ники, номера участников, свои отметки или подробности точки даже после прогрева личного кэша', () => {
  const h = harness(); const a = h.add(1, 'СекретныйНик'); h.post(h.make(a));
  h.sheets.get('Точки поддержки').getRange(2, 1, 1, 7).setValues([[900001, 11, 'МестоСекрет', 'ВремяСекрет', 'КолаСекрет', 'КонтактСекрет', 'да']]);
  h.ctx.teamInvalidate_();
  const member = h.read(a);
  assert.equal(member.supportPoints[0].contact, 'КонтактСекрет');
  const guest = h.read(); const json = JSON.stringify(guest);
  for (const secret of ['СекретныйНик', 'МестоСекрет', 'ВремяСекрет', 'КолаСекрет', 'КонтактСекрет', 'members', 'participantId', '"me"', '"own"']) assert.equal(json.includes(secret), false, secret);
  assert.deepEqual(guest.supportPoints, [{ raceId: 900001, distanceId: 11 }]);
  h.props.TEAM_PUBLIC_SUPPORT_DETAILS = 'да';
  assert.equal(h.read().supportPoints[0].contact, 'КонтактСекрет');
});
test('отключение и перевыпуск ключа действуют даже при тёплом кэше; отметки сохраняются', () => {
  const h = harness(); const old = h.add(1); h.post(h.make(old)); h.read(old);
  const s = h.sheets.get('Участники');
  s.getRange(2, 4).setValue('нет');
  assert.equal(h.read(old).error, 'inactive');
  assert.equal(h.post(h.make(old)).error, 'inactive');
  s.getRange(2, 4).setValue('да');
  const next = crypto.randomBytes(32).toString('hex'); s.getRange(2, 3).setValue(h.ctx.teamHash_(next, h.props.TEAM_SALT));
  assert.equal(h.read(old).error, 'invalid_key');
  assert.equal(h.read(next).own.length, 1);
});
test('кэш сводки раздельный и на 25 секунд; запись и ручное обновление сбрасывают его', () => {
  const h = harness(); const a = h.add(1); h.post(h.make(a)); h.read();
  const person = h.sheets.get('Участники'); person.getRange(2, 2).setValue('Новый ник');
  assert.equal(h.read(a).races[900001].want.members[0].nick, 'Тест 1');
  h.state.now += 25001;
  assert.equal(h.read(a).races[900001].want.members[0].nick, 'Новый ник');
  person.getRange(2, 2).setValue('Ещё один'); h.ctx.onEdit({ range: person.getRange(2, 2) });
  assert.equal(h.read(a).races[900001].want.members[0].nick, 'Ещё один');
  h.post(h.make(a, { state: 'снять' }));
  assert.equal(h.read().races[900001], undefined);
});
test('потеря CacheService не снимает ограничение частоты запросов', () => {
  const h = harness(); const a = h.add(1);
  for (let i = 0; i < 60; i++) { h.cache.clear(); h.post(h.make(a)); }
  h.cache.clear(); assert.equal(h.post(h.make(a)).error, 'rate_limit');
});
test('загрузка рабочего каталога не чаще часа; при недоступности — формат и пометка в журнале', () => {
  const h = harness(); const a = h.add(1); h.props.TEAM_MODE = 'live';
  let receipt = h.post(h.make(a)).receipt;
  assert.equal(receipt.validation, 'по формату');
  assert.equal(h.state.fetches.length, 1);
  h.cache.clear(); h.post(h.make(a));
  assert.equal(h.state.fetches.length, 1);
  h.state.now += 3600001;
  h.state.fetch = () => ({ getResponseCode: () => 200, getContentText: () => JSON.stringify(h.ctx.teamTestCatalog_()) });
  assert.equal(h.post(h.make(a, { raceId: 900002 })).error, 'invalid_race');
  assert.equal(h.state.fetches.length, 2);
  assert.equal(h.post(h.make(a)).receipt.validation, 'по каталогу');
  assert.equal(h.state.fetches.length, 2);
});
test('блокировка занята — никаких отметок и журнала; внутренности ошибки не выходят в ответ', () => {
  const h = harness(); const a = h.add(1); h.state.busy = true;
  assert.equal(h.post(h.make(a)).error, 'busy'); assert.equal(h.read().error, 'busy');
  h.state.busy = false;
  h.state.fail = range => range.sheet.name === 'Журнал';
  const reply = h.post(h.make(a));
  assert.equal(reply.error, 'storage_unavailable'); assert.equal(JSON.stringify(reply).includes('internal-id-secret'), false);
  assert.equal(h.state.locked, false); assert.equal(h.ctx.teamMarks_(h.book).length, 0);
});
for (const phase of ['before-mark', 'after-mark']) test('восстановление сбоя ' + phase + ': повтор без потери или второй строки', () => {
  const h = harness(); const a = h.add(1); const request = h.make(a);
  h.state.fail = r => phase === 'before-mark' ? r.sheet.name === 'Отметки' : r.sheet.name === 'Журнал' && r.col === 9;
  assert.equal(h.post(request).error, 'storage_unavailable');
  assert.equal(h.ctx.teamJournal_(h.book)[0].status, 'ожидает');
  const reply = h.post(request);
  assert.equal(reply.ok, true); assert.equal(reply.receipt.duplicate, true);
  assert.equal(h.ctx.teamMarks_(h.book).length, 1); assert.equal(h.ctx.teamJournal_(h.book).length, 1);
  assert.equal(h.ctx.teamJournal_(h.book)[0].status, 'готово');
});
test('подготовка без UI повторяема, сохраняет данные, формулы и защиты; смена соли блокируется', () => {
  const h = harness(); const a = h.add(1); h.post(h.make(a)); h.ctx.setupTeam();
  assert.equal(h.read(a).own.length, 1);
  assert.equal(h.sheets.get('Участники').protections.length, 1);
  assert.equal(h.sheets.get('Участники').protections[0].open.length, 2);
  assert.equal(h.sheets.get('Сводка').formulas.length, 5);
  const oldSalt = h.props.TEAM_SALT; h.props.TEAM_SALT = crypto.randomUUID();
  assert.throws(() => h.ctx.setupTeam(), /Соль изменилась/);
  assert.equal(h.read(a).error, 'not_configured'); h.props.TEAM_SALT = oldSalt;
  assert.equal(h.read(a).ok, true);
});
test('меню выдаёт ссылку только один раз, хранит хеш; запуск без UI не отзывает доступ', () => {
  const h = harness(); const a = h.add(1); h.post(h.make(a));
  h.state.selection = h.sheets.get('Участники').getRange(2, 2);
  const hash = h.props.TEAM_SALT;
  assert.throws(() => h.ctx.issueTeamLink(), /getUi/); assert.equal(h.read(a).ok, true);
  h.state.ui = true; h.ctx.issueTeamLink();
  const key = h.state.dialog.match(/#key=([a-f0-9]{64})/)[1];
  assert.equal(h.read(a).error, 'invalid_key'); assert.equal(h.read(key).own.length, 1);
  assert.equal(JSON.stringify([...h.sheets.values()].map(s => s.cells)).includes(key), false);
  assert.equal(JSON.stringify(h.props).includes(key), false); assert.equal(h.state.logs.length, 0);
  assert.equal(h.props.TEAM_SALT, hash);
});
test('номер нового участника не переиспользуется после удаления строки', () => {
  const h = harness(); h.state.ui = true;
  const s = h.sheets.get('Участники'); s.getRange(2, 2).setValue('Тест Новый'); h.state.selection = s.getRange(2, 2);
  h.ctx.issueTeamLink(); assert.equal(s.cells[1][0], 1);
  s.deleteRow(2); s.getRange(2, 2).setValue('Тест Следующий'); h.ctx.issueTeamLink();
  assert.equal(s.cells[1][0], 2);
});
test('ручная приёмка проходит через опубликованные обработчики, удаляет временный ключ и не выводит его', () => {
  const h = harness(); const key = h.add(1); h.props.TEAM_CHECK_KEY_ONCE = key;
  h.props.TEAM_WEB_APP_URL = 'https://script.google.com/macros/s/test/exec';
  const result = h.ctx.runTeamAcceptance();
  assert.equal(result.length, 18); assert.ok(result.every(r => r.результат === 'успешно'));
  assert.equal(h.props.TEAM_CHECK_KEY_ONCE, undefined);
  assert.equal(h.ctx.teamMarks_(h.book).length, 0);
  assert.equal(h.sheets.get('Участники').cells[1][3], 'да');
  assert.equal(JSON.stringify(h.state.logs).includes(key), false);
});
test('неверный JSON и слишком большое тело — понятная ошибка', () => {
  const h = harness();
  for (const value of [undefined, { postData: { contents: '{' } }, { postData: { contents: 'x'.repeat(4097) } }]) {
    assert.equal(JSON.parse(h.ctx.doPost(value).getContent()).error, 'invalid_request');
  }
});
test('журнал расширяется за пределы первой тысячи строк', () => {
  const h = harness(); const key = h.add(1); const sheet = h.sheets.get('Журнал');
  // Старые строки журнала не должны мешать приёму новых запросов после исчерпания сетки листа.
  for (let row = 2; row <= 1000; row++) sheet.getRange(row, 1, 1, 11).setValues([
    ['old-request-' + row, 99, 900001, 'хочу', '', 'поставить', new Date(1), 'по каталогу', 'готово', 'нет', 'old']
  ]);
  assert.equal(h.post(h.make(key)).ok, true);
  assert.equal(sheet.getLastRow(), 1001); assert.ok(sheet.getMaxRows() > 1000);
});
test('приёмка live использует реальные номера каталога, отклоняет неверные и не засчитывает резервный формат', () => {
  const h = harness(); const key = h.add(1); h.props.TEAM_MODE = 'live';
  h.props.TEAM_WEB_APP_URL = 'https://script.google.com/macros/s/test/exec'; h.props.TEAM_CHECK_KEY_ONCE = key;
  const route = h.state.fetch;
  const real = { version: 1, races: [{ id: 3, name: 'Старт', distances: [{ id: 2, name: 'А' }, { id: 5, name: 'Б' }] }] };
  h.state.fetch = (url, options) => url.endsWith('/races.json') ?
    { getResponseCode: () => 200, getContentText: () => JSON.stringify(real) } : route(url, options);
  const result = h.ctx.runTeamAcceptance();
  assert.equal(result.length, 18); assert.ok(result.every(r => r.результат === 'успешно'));
  assert.ok(h.ctx.teamJournal_(h.book).every(j => j.raceId === 3 && j.validation === 'по каталогу'));
  h.cache.clear(); h.state.now += 3600001; h.state.fetch = route; h.props.TEAM_CHECK_KEY_ONCE = key;
  assert.throws(() => h.ctx.runTeamAcceptance(), /Каталог недоступен/);
});
