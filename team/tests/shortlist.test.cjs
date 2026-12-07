const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const { test } = require('node:test');
const root = path.join(__dirname, '../..');
const ctx = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(root, 'work/shortlist_storage.js'), 'utf8') + '\nglobalThis.store=ShortlistStorage;', ctx);
const api = ctx.store;
const race = { id: 7, detail: { slots: [
  { id: 1, km: 10.6, nominalKm: 10, name: 'Новое имя', legacyKeys: [[10, 'Старое имя']] },
  { id: 2, km: 2, audience: 'kids', legacyKeys: [[2, '']] }
] } };
const memory = initial => {
  const values = new Map(Object.entries(initial || {}));
  return { values, getItem: k => values.get(k) || null, setItem: (k, v) => values.set(k, v) };
};
const serialized = records => JSON.stringify(records);
const read = (storage, races = [race], legacy = {}) => api.read(storage, races, legacy);

test('v4: Хочу и покупки по старой длине и названию переносятся; старое хранилище не изменяется', () => {
  const old = serialized([['7', { want: true, bought: ['[10,"Старое имя"]', '[2,""]'], previous: ['[10,"Старое имя"]'] }]]);
  const storage = memory({ [api.oldKey]: old });
  const records = read(storage);
  assert.equal(records.get('7').want, true);
  assert.deepEqual([...records.get('7').bought], ['distance:1', 'distance:2']);
  assert.equal(records.get('7').previous[0], 'distance:1');
  assert.equal(storage.getItem(api.oldKey), old);
  assert.equal(JSON.parse(storage.getItem(api.key))[0][1].bought[0], 'distance:1');
});
test('покупка остаётся на месте при переименовании, изменении длины и перестановке дистанций', () => {
  const storage = memory({ [api.oldKey]: serialized([['7', { bought: ['[10,"Старое имя"]'] }]]) });
  read(storage);
  const renamed = JSON.parse(JSON.stringify(race));
  renamed.detail.slots[0].km = 11.3; renamed.detail.slots[0].name = 'Ещё одно имя'; renamed.detail.slots.reverse();
  assert.deepEqual([...read(storage, [renamed]).get('7').bought], ['distance:1']);
});
test('v5 имеет приоритет: снятая покупка не возвращается из резервной v4', () => {
  const storage = memory({ [api.key]: serialized([['7', { want: false, bought: [], previous: [] }]]),
    [api.oldKey]: serialized([['7', { want: true, bought: ['[10,"Старое имя"]'] }]]) });
  const entry = read(storage).get('7');
  assert.equal(entry.want, false); assert.equal(entry.bought.size, 0);
});
test('повторная загрузка не дублирует покупки; нераспознанная отметка сохраняется без догадок', () => {
  const storage = memory({ [api.oldKey]: serialized([['7', { bought: ['[10,"Старое имя"]', 'distance:1', '[99,"Неизвестно"]'] }]]) });
  const one = read(storage); const two = read(storage);
  assert.deepEqual([...one.get('7').bought], ['distance:1', '[99,"Неизвестно"]']);
  assert.deepEqual([...two.get('7').bought], [...one.get('7').bought]);
});
test('v1, v2, v3 сохраняют старые Хочу и выбранные дистанции', () => {
  const legacy = { 'old-race': 7 };
  const v1 = read(memory({ 'russia-races-2027-shortlist-v1': serialized(['old-race']) }), [race], legacy);
  assert.equal(v1.get('7').want, true);
  const v2 = read(memory({ 'russia-races-2027-shortlist-v2': serialized([['old-race', ['[10,"Старое имя"]']]]) }), [race], legacy);
  assert.equal(v2.get('7').previous[0], 'distance:1');
  const v3 = read(memory({ 'russia-races-2027-shortlist-v3': serialized([['old-race', { want: true, bought: ['[10,"Старое имя"]'] }]]) }), [race], legacy);
  assert.equal(v3.get('7').bought.has('distance:1'), true);
});
test('запрет записи в localStorage не теряет текущие отметки в памяти и не трогает v4', () => {
  const old = serialized([['7', { bought: ['[10,"Старое имя"]'] }]]);
  const storage = memory({ [api.oldKey]: old }); storage.setItem = () => { throw Error('quota'); };
  assert.equal(read(storage).get('7').bought.has('distance:1'), true);
  assert.equal(storage.getItem(api.oldKey), old);
});
test('повреждённое или недоступное хранилище не ломает календарь', () => {
  assert.equal(read(memory({ [api.oldKey]: '{' })).size, 0);
  assert.equal(read({ getItem() { throw Error('denied'); }, setItem() { throw Error('denied'); } }).size, 0);
});
test('явная замена дистанции переносит её номер; отмена без замены сохраняет исходную покупку', () => {
  const replaced = JSON.parse(JSON.stringify(race));
  replaced.detail.retiredSlots = [{ id: 3, legacyKeys: [[15, 'Старая']], replacedBy: 1 },
    { id: 4, legacyKeys: [[20, 'Отменённая']], replacedBy: null }];
  const storage = memory({ [api.oldKey]: serialized([['7', { bought: ['[15,"Старая"]', '[20,"Отменённая"]'] }]]) });
  assert.deepEqual([...read(storage, [replaced]).get('7').bought], ['distance:1', 'distance:4']);
});
test('все покупки текущего календаря переходят с v4 на постоянные номера', () => {
  const details = JSON.parse(fs.readFileSync(path.join(root, 'work/race_details.json'), 'utf8'));
  const races = fs.readFileSync(path.join(root, 'work/races.txt'), 'utf8').split(/\r?\n/).filter(line => /^\d+\|/.test(line))
    .map(line => { const fields = line.split('|'); return { id: Number(fields[0]), detail: details[fields[8]] || {} }; });
  const legacy = races.map(r => [String(r.id), { want: true, bought: (r.detail.slots || []).map(s => JSON.stringify(s.legacyKeys[0])), previous: [] }]);
  const storage = memory({ [api.oldKey]: serialized(legacy) });
  const records = read(storage, races);
  let count = 0;
  for (const r of races) for (const slot of r.detail.slots || []) {
    assert.equal(records.get(String(r.id)).bought.has('distance:' + slot.id), true, r.id + '/' + slot.id); count++;
  }
  const registered = JSON.parse(fs.readFileSync(path.join(root, 'work/distance_ids.json'), 'utf8'));
  const retiredCount = races.reduce((sum, race) => sum + (race.detail.retiredSlots || []).length, 0);
  assert.equal(count + retiredCount, Object.values(registered.races).reduce((sum, ids) => sum + ids.length, 0));
});
test('реальные обработчики страницы находят перенесённые покупки по номеру дистанции', () => {
  const context = vm.createContext({});
  const source = fs.readFileSync(path.join(root, 'work/planning.js'), 'utf8');
  const option = source.slice(source.indexOf('function optionKey('), source.indexOf('function wantedOptions('));
  const options = source.slice(source.indexOf('function raceOptions('), source.indexOf('function showPrice('));
  vm.runInContext(fs.readFileSync(path.join(root, 'work/shortlist_storage.js'), 'utf8') +
    '\nconst teamConfig=null; const stableKey=r=>String(r.id); const savedRaces=new Map([["7",{bought:new Set(["distance:1"])}]]);\n' + option + options, context);
  const result = context.boughtOptions(race);
  assert.equal(result.length, 1); assert.equal(result[0].id, 1);
});
