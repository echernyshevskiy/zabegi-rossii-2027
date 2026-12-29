const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const crypto = require('node:crypto');

function harness(options = {}) {
  const state = { now: Date.now(), busy: false, locked: false, fetches: [], fail: null, logs: [], ui: false, calls: [] };
  const props = { TEAM_SALT: crypto.randomUUID(), TEAM_WEB_APP_URL:'https://script.google.com/macros/s/test/exec' };
  const cache = new Map(),triggers=[];
  class Range {
    constructor(sheet, row, col, rows = 1, cols = 1) { Object.assign(this, { sheet, row, col, rows, cols }); }
    getValues() { state.calls.push({ method: 'getValues', sheet: this.sheet.name }); return Array.from({ length: this.rows }, (_, i) => Array.from({ length: this.cols }, (_, j) => this.sheet.cells[this.row - 1 + i]?.[this.col - 1 + j] ?? '')); }
    setValues(values) {
      state.calls.push({ method: 'setValues', sheet: this.sheet.name });
      if (state.fail && state.fail(this)) { state.fail = null; throw new Error('internal-id-secret'); }
      for (let i = 0; i < this.rows; i++) {
        const row = this.row - 1 + i;
        this.sheet.cells[row] ||= [];
        for (let j = 0; j < this.cols; j++) this.sheet.cells[row][this.col - 1 + j] = values[i][j];
      }
      return this;
    }
    setValue(value) { return this.setValues([[value]]); }
    setFontWeight() { return this; }
    setDataValidation(value) { this.sheet.validations ||= []; this.sheet.validations.push({row:this.row,col:this.col,rows:this.rows,cols:this.cols,value}); return this; }
    setNumberFormat() { return this; }
    setFontSize() { return this; }
    setBackground() { return this; }
    setFormulas(formulas) { this.sheet.formulas = formulas; return this; }
    getFormula() { return ''; }
    getSheet() { return this.sheet; }
    getRow() { return this.row; }
    getNumRows() { return this.rows; }
  }
  class Sheet {
    constructor(name) { this.name = name; this.cells = []; this.protections = []; }
    getName() { return this.name; }
    getLastRow() { state.calls.push({ method: 'getLastRow', sheet: this.name }); let n = this.cells.length; while (n && !(this.cells[n - 1] || []).some(v => v !== '' && v != null)) n--; return n; }
    getMaxRows() { return this.maxRows || 1000; }
    insertRowsAfter(after, count) { this.maxRows = after + count; }
    getRange(...args) { return new Range(this, ...args); }
    setFrozenRows() {}
    setColumnWidth() {}
    clear() { this.cells = []; }
    getCharts() { return (this.charts ||= []).slice(); }
    removeChart(chart) { this.charts.splice(this.charts.indexOf(chart), 1); }
    insertChart(chart) { (this.charts ||= []).push(chart); }
    newChart() {
      const chart = { ranges: [], options: {} };
      const builder = { setChartType(v) { chart.type = v; return builder; }, addRange(v) { chart.ranges.push(v); return builder; },
        setNumHeaders() { return builder; }, setPosition(row, col) { chart.position = [row, col]; return builder; },
        setOption(k, v) { chart.options[k] = v; return builder; }, build: () => chart };
      return builder;
    }
    getProtections() { return this.protections; }
    protect() {
      const protection = { description: '', setDescription(v) { this.description = v; return this; },
        getDescription() { return this.description; }, setWarningOnly(v) { this.warning = v; return this; },
        setUnprotectedRanges(v) { this.open = v; return this; } };
      this.protections.push(protection); return protection;
    }
    deleteRow(row) { this.cells.splice(row - 1, 1); }
  }
  const sheets = new Map();
  const book = { getId: () => 'test-book', getSheetByName: name => { state.calls.push({ method: 'getSheetByName' }); return sheets.get(name) || null; },
    insertSheet(name) { const s = new Sheet(name); sheets.set(name, s); return s; },
    toast(message,title){state.toasts ||= [];state.toasts.push({message,title});},
    getOwner: () => ({ getEmail: () => 'owner@example.invalid' }),
    getSpreadsheetLocale: () => 'ru_RU', getActiveRange: () => state.selection };
  const properties = { getProperties() {state.calls.push({method:'getProperties'});return {...props};}, getProperty: k => { state.calls.push({ method: 'getProperty' }); return props[k] ?? null; }, setProperty(k, v) {
      state.calls.push({ method: 'setProperty' });
      if (state.failProperty && state.failProperty(k, v)) { state.failProperty = null; throw Error('property-secret'); }
      props[k] = String(v); return this; },
    setProperties(values) { Object.assign(props, values); return this; }, deleteProperty(k) { delete props[k]; return this; } };
  class TestDate extends Date { constructor(...args) { super(...(args.length ? args : [state.now])); } static now() { return state.now; } }
  const ctx = vm.createContext({ Date: TestDate,
    Charts: { ChartType: { BAR: 'BAR', COLUMN: 'COLUMN' } },
    console: { log: v => state.logs.push(v) },
    PropertiesService: { getScriptProperties: () => properties },
    SpreadsheetApp: { getActiveSpreadsheet: () => book, openById: id => { state.calls.push({ method: 'openById' }); if (id !== 'test-book') throw Error('book'); return book; },
      flush() { state.calls.push({ method: 'flush' }); if (state.failFlush && state.failFlush()) { state.failFlush = null; throw Error('flush-secret'); } }, ProtectionType: { SHEET: 'sheet' },
      newDataValidation() { return { requireValueInList(values) { this.values=values; return this; }, requireValueInRange(range) { this.range=range; return this; }, setAllowInvalid(value) { this.allowInvalid=value; return this; }, build() { return {...this}; } }; },
      getUi() {
        if (!state.ui) throw Error('Cannot call SpreadsheetApp.getUi() from this context.');
        return { alert(message) { (state.alerts ||= []).push(message); }, showModalDialog(html) { state.dialog = html.value; }, createMenu() { return { addItem(title, handler) { (state.menu ||= []).push([title, handler]); return this; }, addToUi() {} }; } };
      } },
    Utilities: { getUuid: () => crypto.randomUUID(), DigestAlgorithm: { SHA_256: 'sha256' }, Charset: { UTF_8: 'utf8' },
      formatDate: (date, timezone, pattern) => {
        if (timezone !== 'Europe/Moscow' || pattern !== 'yyyy-MM-dd') throw Error('unexpected format');
        return new Date(date.getTime() + 3 * 3600000).toISOString().slice(0,10);
      },
      computeDigest: (_, value) => [...crypto.createHash('sha256').update(value).digest()] },
    LockService: { getDocumentLock: () => ({ tryLock() { return !state.documentBusy; }, releaseLock() {} }), getScriptLock: () => ({ tryLock() { if (state.busy || state.locked) return false; state.locked = true; return true; }, releaseLock() { state.locked = false; } }) },
    CacheService: { getScriptCache: () => ({ get(k) { const e = cache.get(k); return e && e.until > state.now ? e.value : null; },
      put(k, v, ttl) { cache.set(k, { value: v, until: state.now + ttl * 1000 }); },
      removeAll(keys) { for(const k of keys)cache.delete(k); },
      getAll(keys) { return Object.fromEntries(keys.flatMap(k=>{const e=cache.get(k);return e&&e.until>state.now?[[k,e.value]]:[];})); },
      putAll(values,ttl) { for(const [k,v]of Object.entries(values))cache.set(k,{value:v,until:state.now+ttl*1000}); } }) },
    ScriptApp: {getProjectTriggers:()=>triggers.slice(),deleteTrigger(t){triggers.splice(triggers.indexOf(t),1);},
      newTrigger(name){return {timeBased(){return this;},everyMinutes(n){this.interval=n;return this;},atHour(n){this.hour=n;return this;},everyDays(n){this.days=n;return this;},inTimezone(value){this.timezone=value;return this;},create(){const t={getHandlerFunction:()=>name,interval:this.interval,hour:this.hour,days:this.days,timezone:this.timezone};triggers.push(t);return t;}};}},
    Session: { getEffectiveUser: () => ({ getEmail: () => 'owner@example.invalid' }) },
    MailApp: { getRemainingDailyQuota: () => 100, sendEmail(message) {
      state.emails ||= []; if(state.failMail) throw Error('mail-secret'); state.emails.push(message);
    } },
    ContentService: { MimeType: { JSON: 'json' }, createTextOutput(text) { return { getContent: () => text, setMimeType() { return this; } }; } },
    HtmlService: { createHtmlOutput(value) { return { value, setWidth() { return this; }, setHeight() { return this; } }; } },
    UrlFetchApp: { fetch(url, options) { state.fetches.push({ url, options }); return state.fetch(url, options); } }
  });
  for (const file of ['Logic.gs', 'FastCodec.gs', 'FastStore.gs', 'Web.gs', 'Join.gs', 'Contacts.gs', 'Owner.gs', 'Acceptance.gs', 'Pilot.gs', 'Stats.gs', 'Mayors.gs']) {
    vm.runInContext(file === 'Web.gs' && options.webSource || fs.readFileSync(path.join(__dirname, '../apps_script', file), 'utf8'), ctx, { filename: file });
  }
  ctx.setupTeam();
  const decode = output => JSON.parse(output.getContent());
  const read = key => decode(ctx.doGet({ parameter: key ? { key } : {} }));
  const post = value => decode(ctx.doPost({ postData: { contents: JSON.stringify(value) } }));
  function timeId() {const r=crypto.randomUUID(),stamp=state.now.toString(16).padStart(12,'0');return stamp.slice(0,8)+'-'+stamp.slice(8)+'-7'+r.slice(15,18)+r.slice(18);}
  const make = (key, changes = {}) => ({ protocol: 'team-marks-v1', key, raceId: 900001,
    requestId: timeId(), kind: 'хочу', state: 'поставить', ...changes });
  function add(id, nick = 'Тест ' + id, active = 'да') {
    const key = crypto.randomBytes(32).toString('hex');
    const s = sheets.get('Участники');
    s.getRange(s.getLastRow() + 1, 1, 1, 6).setValues([[id, nick, ctx.teamHash_(key, props.TEAM_SALT), active, new TestDate(), new TestDate()]]);
    return key;
  }
  state.fetch = (url, options) => {
    if (url.startsWith('https://script.google.com/')) {
      const data = options?.method === 'post' ? post(JSON.parse(options.payload)) : read(new URL(url).searchParams.get('key'));
      return { getResponseCode: () => 200, getContentText: () => JSON.stringify(data) };
    }
    throw Error('offline-url-secret');
  };
  return { ctx, core: ctx.TeamCore, state, props, cache, sheets, book, triggers, add, read, post, make,
    plain: value => JSON.parse(JSON.stringify(value)) };
}
module.exports = { harness };
