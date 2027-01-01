const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const { test } = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../../work/planning.js'), 'utf8');
const typographyContext = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../../work/typography.js'), 'utf8') + ';globalThis.T=Typography', typographyContext);
const Typography = typographyContext.T;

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
  const context = vm.createContext({ get, Typography, document: { querySelectorAll: () => [quickButton] },
    make: (_tag,attrs={},label='') => ({...attrs,textContent:label,append() {}}), crossIcon() {}, focused: null });
  vm.runInContext(`
    const controls={query:{value:''},region:{value:'',selectedOptions:[{textContent:'Регион'}]}};
    const quickFilters=new Set(),quickLabels={teamRun:'Бегут наши атлеты'};
    let pointFilter=null,selected=[],filterOrder=[],activeFilters=new Map();
    const races=[{}];
    const organizerLabels=new Map([['brand','Brand']]);
    const raceCount=n=>n+' забегов';
    const filterEmptyMessage=()=>'',pastPeriod=false;
    function refresh() {
      drawFilterChips();
      drawFilterResults(controls.query.value||controls.organizer?.value||quickFilters.size||pointFilter?0:1,false);
    }
  ` + source.slice(source.indexOf('let filterUndo='), source.indexOf("get('toggle-filters').onclick")) +
    source.slice(source.indexOf('function drawFilterResults('), source.indexOf('function goToCatalog(')), context);
  return { run: code => vm.runInContext(code, context), get, context };
}

test('F3: zero results show the empty state; last query removal is reversible', () => {
  const h = harness();
  h.run(`controls.query.value='Нет такого старта 🧭';refresh()`);
  assert.equal(h.get('catalog-empty').hidden, false);
  assert.equal(h.get('undo-filter').hidden, false);
  h.get('undo-filter').onclick();
  assert.equal(h.run('controls.query.value'), '');
  assert.equal(h.get('catalog-empty').hidden, true);
  assert.equal(h.context.focused, 'restore-filter');
  h.get('restore-filter').onclick();
  assert.equal(h.run('controls.query.value'), 'Нет такого старта 🧭');
  assert.equal(h.get('catalog-empty').hidden, false);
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

test('race type selects a surface or a format on any surface', () => {
  const html = fs.readFileSync(path.join(__dirname, '../../work/report.template.html'), 'utf8');
  const context = vm.createContext({ raceOptions: race => race.detail.slots });
  vm.runInContext(html.match(/function isBackyard\(race\).*/)[0] +
    source.slice(source.indexOf('function matchesKind('), source.indexOf('function hasSupportPoint(')), context);
  const race = (kind, name, slot = '') => ({ kind, name, detail: { slots: [{ name: slot }] } });
  const races = [race('A', 'Городской забег'), race('T', 'Лесной бэкъярд'), race('A', 'Марафон', 'Эстафета 4×10')];
  const pick = value => races.map((item, i) => context.matchesKind(item, value) ? i : -1).filter(i => i >= 0).join();
  assert.deepEqual(['', 'A', 'T', 'backyard', 'relay'].map(pick), ['0,1,2', '0,2', '1', '1', '2']);
});

test('kids courses read «distance · дети», drop generic words and boys/girls, keep their own names', () => {
  const context = vm.createContext({ optionLabel: option => option.label, distanceLabel: km => km * 1000 + ' м' });
  vm.runInContext(source.slice(source.indexOf('function kidsCourseLabel('), source.indexOf('function orderedCourses(')), context);
  const show = (label, km = 0.5) => context.kidsCourseLabel({ label, km });
  assert.deepEqual(['Детский · 500 м', 'Детский забег · 1 км', 'Детские забеги · 1 км', 'Детский старт', 'FUN RUN · 1 км (детский)',
    'Детская миля · 400 м', 'Детский трейл · 500 м', '1 км', '500 м, мальчики', '500 м, девочки'].map(label => show(label)),
  ['500 м · дети', '1 км · дети', '1 км · дети', '500 м · дети', 'FUN RUN · 1 км · дети', 'Детская миля · 400 м',
    'Детский трейл · 500 м', '1 км · дети', '500 м · дети', '500 м · дети']);
});

test('F3: a month with other matches keeps navigation enabled', () => {
  const h = harness();
  h.run('drawFilterResults(0,true)');
  assert.equal(h.get('catalog-empty').hidden, true);
  assert.equal(h.get('undo-filter').hidden, true);
});

const template=fs.readFileSync(path.join(__dirname,'../../work/report.template.html'),'utf8').replaceAll('\r\n','\n');

test('F3: undo restores an organizer even after its option was removed by dropdown search',()=>{
  const h=harness();
  // Настоящий код списка организаторов из шаблона; в отфильтрованном списке выбранной строки нет.
  h.run(template.slice(template.indexOf('function organizerControl('),template.indexOf('const raceOrganizers='))+
    `;controls.organizer=organizerControl({querySelectorAll:()=>[]},organizerLabels);
    controls.organizer.value='brand';refresh()`);
  h.get('undo-filter').onclick();
  assert.equal(h.run('controls.organizer.value'),'');
  h.get('restore-filter').onclick();
  assert.equal(h.run('controls.organizer.value'),'brand');
  assert.equal(h.run('controls.organizer.selectedOptions[0].textContent'),'Brand');
});

test('organizer list: not a native select, stays open until a row is chosen, no keyboard on touch screens',()=>{
  // iPhone не показывает строки <select size>, а нажатие по нему закрывало панель вместе с системным списком.
  assert.doesNotMatch(template,/<select\b[^>]*\ssize=/);
  assert.match(template,/<div id="organizer" [^>]*role="listbox"/);
  const handlers={},calls=[];
  const list={value:'',addEventListener:(type,handler)=>{handlers[type]=handler;},
    dispatchEvent:event=>calls.push('change:'+list.value)};
  const context=vm.createContext({controls:{organizer:list},Event:class{},
    get:()=>({set open(value){calls.push('open:'+value);},focus(){calls.push('focus');}})});
  vm.runInContext(template.slice(template.indexOf('function closeOrganizer()'),
    template.indexOf("controls.organizer.addEventListener('keydown'")),context);
  handlers.click({target:{closest:()=>null}});
  assert.deepEqual(calls,[],'a tap on the list itself or a group title keeps the panel open');
  handlers.click({target:{closest:()=>({dataset:{value:'brand'}})}});
  assert.deepEqual(calls,['change:brand','open:false','focus']);
  assert.match(template,/if \(!matchMedia\('\(pointer: coarse\)'\)\.matches\) get\('organizer-search'\)\.focus/);
});

test('team filters: «Хотят» includes bought slots, «Бегут» only bought slots', () => {
  const context = vm.createContext({});
  vm.runInContext(`const quickFilters=new Set();
    const teamActivity={like:{want:2,run:0},slot:{want:0,run:1},both:{want:1,run:3},none:{want:0,run:0}};
    const stableKey=race=>race,legacyRaceKey=race=>race;
  ` + source.slice(source.indexOf('function matchesTeamFilters('), source.indexOf('function teamLabel(')), context);
  const shown = (...filters) => vm.runInContext(`quickFilters.clear();${JSON.stringify(filters)}.forEach(f=>quickFilters.add(f));
    ['like','slot','both','none','unknown'].filter(matchesTeamFilters).join()`, context);
  assert.equal(shown(), 'like,slot,both,none,unknown');
  assert.equal(shown('teamWant'), 'like,slot,both');
  assert.equal(shown('teamRun'), 'slot,both');
  assert.equal(shown('teamWant', 'teamRun'), 'slot,both');
});
