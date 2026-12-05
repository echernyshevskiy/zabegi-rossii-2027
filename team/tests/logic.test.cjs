// Только Logic.gs: никакие сервисы Google, их подстановки и сеть не загружаются.
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const assert = require('node:assert/strict');
const { test } = require('node:test');
const ctx = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../apps_script/Logic.gs'), 'utf8'), ctx);
const core = ctx.TeamCore;
const people = [{ id: 1, nick: 'А', keyHash: 'hash-a', active: true },
  { id: 2, nick: 'Б', keyHash: 'hash-b', active: false }];
const list = { version: 1, races: [{ id: 7, name: 'Старт', distances: [{ id: 1, name: 'А' }, { id: 2, name: 'Б' }] }] };
const request = changes => core.request({ protocol: core.protocol, key: 'a'.repeat(64),
  requestId: 'request-0000000001', raceId: 7, kind: 'хочу', state: 'поставить', ...changes });
const plain = v => JSON.parse(JSON.stringify(v));
const error = code => e => e.code === code;

test('чистая логика: неизвестный и отключённый ключ не дают доступа', () => {
  assert.equal(core.authenticate(people, 'hash-a').id, 1);
  assert.throws(() => core.authenticate(people, 'unknown'), error('invalid_key'));
  assert.throws(() => core.authenticate(people, 'hash-b'), error('inactive'));
});
test('чистая логика: проверка формата, существования старта и связи дистанции со стартом', () => {
  for (const changes of [{ state: 'toggle' }, { raceId: '7' }, { kind: 'купил' }, { participantId: 2 }]) {
    assert.throws(() => request(changes), error('invalid_request'));
  }
  assert.equal(core.validateRace(request(), list), 'по каталогу');
  assert.throws(() => core.validateRace(request({ raceId: 8 }), list), error('invalid_race'));
  assert.throws(() => core.validateRace(request({ kind: 'купил', distanceId: 3 }), list), error('invalid_distance'));
  assert.equal(core.validateRace(request(), null), 'по формату');
});
test('чистая логика: повторы и конфликт номера запроса; старый запрос не возвращает снятую отметку', () => {
  const r = request(); const first = core.plan(r, people[0], [], [], list, 1000).entry;
  const marks = core.apply([], first);
  const journal = [{ ...first, status: 'готово' }];
  assert.equal(core.plan(r, people[0], marks, journal, list, 2000).duplicate, true);
  assert.equal(core.plan(r, people[0], [], journal, list, 3000).duplicate, true);
  assert.throws(() => core.plan({ ...r, state: 'снять' }, people[0], marks, journal, list, 3000), error('request_conflict'));
  const remove = core.plan(request({ state: 'снять', requestId: 'request-0000000002' }), people[0], marks, journal, list, 2000).entry;
  assert.equal(core.apply(marks, remove).length, 0);
  assert.equal(core.apply(core.apply(marks, remove), remove).length, 0);
});
test('чистая логика: лимит скользящей минуты не затрагивает повторы', () => {
  const r = request();
  const journal = Array.from({ length: 60 }, (_, i) => ({ participantId: 1, at: 1000,
    requestId: i ? 'request-' + i : r.requestId, fingerprint: core.fingerprint(r) }));
  assert.equal(core.plan(r, people[0], [], journal, list, 2000).duplicate, true);
  assert.throws(() => core.plan(request({ requestId: 'request-0000000002' }), people[0], [], journal, list, 2000), error('rate_limit'));
  assert.equal(core.plan(request({ requestId: 'request-0000000002' }), people[0], [], journal, list, 61000).duplicate, false);
});
test('чистая логика: снятие затрагивает только владельца, а не другого участника', () => {
  const a = { raceId: 7, participantId: 1, kind: 'хочу', distanceId: null, updatedAt: 1 };
  const b = { ...a, participantId: 2 };
  const result = core.apply([a, b], { ...a, state: 'снять' });
  assert.deepEqual(plain(result), [b]);
});
test('чистая логика: покупки не дублируют человека; после снятия всех покупок Хочу возвращается', () => {
  const want = { raceId: 7, participantId: 1, kind: 'хочу', distanceId: null, updatedAt: 1 };
  const buy = { ...want, kind: 'купил', distanceId: 1 };
  const marks = [want, buy, { ...buy, distanceId: 2 }, buy];
  const race = core.summary(people, marks, [], true, false).races[7];
  assert.equal(race.want.count, 0); assert.equal(race.run.count, 1);
  assert.equal(race.distances[1].count, 1); assert.equal(race.distances[2].count, 1);
  const restored = core.summary(people, [want], [], true, false).races[7];
  assert.equal(restored.want.count, 1); assert.equal(restored.run.count, 0);
  const publicJson = JSON.stringify(core.summary(people, marks, [], false, false));
  assert.equal(publicJson.includes('nick'), false); assert.equal(publicJson.includes('members'), false);
});
