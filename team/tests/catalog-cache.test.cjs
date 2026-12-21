const assert = require('node:assert/strict'), { test } = require('node:test');
const { harness } = require('./team-harness.cjs');
// Значения из vm-контекста сравниваем по содержимому.
const plain = value => JSON.parse(JSON.stringify(value));
const catalog = (starts, distances = 4) => ({ version: 1, races: Array.from({ length: starts }, (_, i) => ({ id: i + 1,
  name: 'Забег ' + (i + 1), distances: Array.from({ length: distances }, (_, j) => ({ id: j + 1, name: (j + 1) + ' км' })) })) });
function live(value) {
  const h = harness(), key = h.add(1), text = JSON.stringify(value), route = h.state.fetch;
  h.props.TEAM_MODE = 'live';
  h.state.fetch = (url, options) => url.endsWith('/races.json') ?
    { getResponseCode: () => 200, getContentText: () => text } : route(url, options);
  const downloads = () => h.state.fetches.filter(f => f.url.endsWith('/races.json')).length;
  return { h, key, text, downloads };
}
const cached = h => [...h.cache].filter(([k]) => k.startsWith('catalog')).map(([, e]) => e.value);
test('кэш каталога: большой каталог помещается, и следующие отметки сверяются по нему без повторной загрузки', () => {
  const { h, key, text, downloads } = live(catalog(1400));
  assert.ok(Buffer.byteLength(text) > 95000 && text.length <= 250000);
  for (const raceId of [1, 700, 1400]) {
    assert.equal(h.post(h.make(key, { raceId, kind: 'купил', distanceId: 4 })).receipt.validation, 'по каталогу');
  }
  assert.equal(downloads(), 1); assert.equal(cached(h).length, 1); assert.equal(cached(h)[0].includes('Забег'), false);
  assert.equal(h.post(h.make(key, { raceId: 1401 })).error, 'invalid_race');
  assert.equal(h.post(h.make(key, { raceId: 1, kind: 'купил', distanceId: 5 })).error, 'invalid_distance');
  assert.equal(downloads(), 1);
});
test('кэш каталога: номера 3000 стартов помещаются в предел CacheService и восстанавливаются', () => {
  const h = harness(), full = catalog(3000, 6), packed = h.ctx.teamPackCatalog_(full);
  h.ctx.teamPutCache_('size-check', packed, 3600, 95000);
  const restored = h.core.catalog(h.ctx.teamUnpackCatalog_(h.ctx.teamGetCache_('size-check')));
  assert.equal(restored.races.length, 3000);
  assert.deepEqual(plain(restored.races[2999]), { id: 3000, name: '',
    distances: [1, 2, 3, 4, 5, 6].map(id => ({ id, name: '' })) });
});
test('кэш каталога: быстрое хранилище тоже сверяет по номерам из кэша', () => {
  const { h, key, downloads } = live(catalog(1400));
  h.ctx.enableTeamFastStore();
  for (const raceId of [1, 1400]) {
    const reply = h.post(h.make(key, { raceId }));
    assert.equal(reply.store, 'fast'); assert.equal(reply.receipt.validation, 'по каталогу');
  }
  assert.equal(downloads(), 1);
  assert.equal(h.post(h.make(key, { raceId: 1, kind: 'купил', distanceId: 9 })).error, 'invalid_distance');
});
test('кэш каталога: списки точек поддержки получают названия и при заполненном кэше', () => {
  const { h } = live(catalog(3));
  h.ctx.teamCatalog_(h.ctx.teamConfig_(), h.state.now);
  h.ctx.setupTeamSupportPoints(); h.ctx.refreshTeamSupportPointsDaily();
  const list = h.sheets.get('Каталог для точек');
  assert.equal(list.cells[1][0], '1 · Забег 1'); assert.equal(list.cells[1][1], '1 / 1 · Забег 1 · 1 км');
});
test('кэш каталога: значение прежнего вида под прежним ключом не мешает', () => {
  const { h, key, downloads } = live(catalog(3));
  const source = h.ctx.teamHash_(h.ctx.teamConfig_().catalogUrl, 'catalog');
  h.ctx.teamPutCache_('catalog:' + source, catalog(1), 3600, 95000);
  assert.equal(h.post(h.make(key, { raceId: 3 })).receipt.validation, 'по каталогу');
  assert.equal(downloads(), 1);
});
