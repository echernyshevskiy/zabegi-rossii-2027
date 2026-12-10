const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const { test } = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../../work/planning.js'), 'utf8');

// Exercise the shipped filter handlers with a small DOM adapter, without network.
function harness() {
  const elements = new Map();
  const get = id => {
    if (!elements.has(id)) elements.set(id, {
      id, hidden: false, textContent: '', children: [],
      replaceChildren(...children) { this.children = children; },
      append() {}, setAttribute() {}, getClientRects() { return [1]; },
      focus() { context.focused = id; }
    });
    return elements.get(id);
  };
  const quickButton = get('quick-run');
  quickButton.dataset = { filter: 'teamRun' };
  const context = vm.createContext({ get, document: { querySelectorAll: () => [quickButton] },
    make: () => ({ append() {} }), crossIcon() {}, focused: null });
  vm.runInContext(`
    const controls={query:{value:''},region:{value:'',selectedOptions:[{textContent:'Регион'}]}};
    const quickFilters=new Set(),quickLabels={teamRun:'Бегут наши атлеты'};
    let pointFilter=null,selected=[],filterOrder=[],activeFilters=new Map();
    const races=[{}];
    const raceCount=n=>n+' забегов';
    const filterEmptyMessage=()=>'';
    function refresh() {
      drawFilterChips();
      drawFilterResults(controls.query.value||quickFilters.size||pointFilter?0:1,false);
    }
  ` + source.slice(source.indexOf('let filterUndo='), source.indexOf("get('toggle-filters').onclick")) +
    source.slice(source.indexOf('function drawFilterResults('), source.indexOf('function goToCatalog(')), context);
  return { run: code => vm.runInContext(code, context), get, context };
}

test('F3: zero results disable the stable action; last query removal is reversible', () => {
  const h = harness();
  h.run(`controls.query.value='Нет такого старта 🧭';refresh()`);
  assert.equal(h.get('show-results').disabled, true);
  assert.equal(h.get('undo-filter').hidden, false);
  h.get('undo-filter').onclick();
  assert.equal(h.run('controls.query.value'), '');
  assert.equal(h.get('show-results').disabled, false);
  assert.equal(h.context.focused, 'restore-filter');
  h.get('restore-filter').onclick();
  assert.equal(h.run('controls.query.value'), 'Нет такого старта 🧭');
  assert.equal(h.get('show-results').disabled, true);
  assert.equal(h.context.focused, 'undo-filter');
});

test('F3: quick filters and selected map point survive undo with their other filters', () => {
  const h = harness();
  h.run(`controls.query.value='Москва';quickFilters.add('teamRun');refresh()`);
  h.get('undo-filter').onclick();
  assert.equal(h.run('quickFilters.size'), 0);
  assert.equal(h.run('controls.query.value'), 'Москва');
  h.get('restore-filter').onclick();
  assert.equal(h.run(`quickFilters.has('teamRun')`), true);
  h.run(`pointFilter={label:'На карте',ids:new Set([7,8])};selected=[7,8];refresh()`);
  h.get('undo-filter').onclick();
  assert.equal(h.run('pointFilter'), null);
  h.get('restore-filter').onclick();
  assert.equal(h.run('JSON.stringify([...pointFilter.ids])'), '[7,8]');
  assert.equal(h.run('JSON.stringify(selected)'), '[7,8]');
  assert.equal(h.run('controls.query.value'), 'Москва');
});

test('F3: new filter edits invalidate undo; background refresh preserves it', () => {
  const h = harness();
  h.run(`controls.query.value='Нет';refresh()`);
  h.get('undo-filter').onclick();
  h.run('refresh()');
  assert.equal(h.get('filter-undo-notice').hidden, false);
  h.run(`controls.query.value='Новый поиск';refresh()`);
  assert.equal(h.get('filter-undo-notice').hidden, true);
  h.get('restore-filter').onclick();
  assert.equal(h.run('controls.query.value'), 'Новый поиск');
});

test('F3: a month with other matches keeps navigation enabled', () => {
  const h = harness();
  h.run('drawFilterResults(0,true)');
  assert.equal(h.get('show-results').disabled, false);
  assert.equal(h.get('catalog-empty').hidden, true);
  assert.equal(h.get('undo-filter').hidden, true);
});
