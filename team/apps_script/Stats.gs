// Лист «Статистика»: только владелец и таймер, из doGet/doPost не вызывается. Исходные листы только читаются.
// На лист попадают лишь количества и названия забегов: ни ников, ни хешей ключей, ни контактов, ни текстов.
// Общая блокировка скрипта не берётся: расчёт и графики не задерживают сохранение отметок.
var TEAM_STATS_SHEET = 'Статистика';
var TEAM_STATS_TITLE = 'Статистика команды';
var TEAM_STATS_DAY = 86400000, TEAM_STATS_MSK = 3 * 3600000;
var TEAM_STATS_MONTHS = ['Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь', 'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь'];
var TEAM_STATS_KINDS = { A: 'Асфальт', C: 'Сититрейл', M: 'Горный трейл', T: 'Трейл', U: 'Покрытие не указано' };
var TEAM_STATS_UNKNOWN = 'Нет данных о забеге';
var TEAM_STATS_QUEUES = {
  proposals: { title: 'Заявки забегов', column: 11, statuses: ['Новое', 'На проверке', 'Добавлено', 'Отклонено'], done: ['Добавлено', 'Отклонено'] },
  contacts: { title: 'Обращения гостей', column: 7, statuses: ['Новое', 'На проверке', 'К передаче', 'Передано', 'Закрыто'], done: ['Передано', 'Закрыто'] }
};

// ---- Чистый расчёт: без обращений к Google. ----

// Номер суток по Москве (UTC+3 без перехода на летнее время).
function teamStatsDay_(at) { return Math.floor((at + TEAM_STATS_MSK) / TEAM_STATS_DAY); }
// Понедельник той же недели. Сутки 0 (1 января 1970) были четвергом.
function teamStatsMonday_(day) { return day - ((day + 3) % 7); }
function teamStatsDate_(day) {
  const iso = new Date(day * TEAM_STATS_DAY).toISOString();
  return iso.slice(8, 10) + '.' + iso.slice(5, 7);
}
function teamStatsQueue_(name, statuses) {
  const spec = TEAM_STATS_QUEUES[name];
  if (!statuses) return null;
  const counts = spec.statuses.map(status => [status, statuses.filter(value => value === status).length]);
  const other = statuses.filter(value => !spec.statuses.includes(value)).length;
  // Чужой текст статуса на лист не переносится: только количество.
  if (other) counts.push(['Другой или пустой статус', other]);
  return { title: spec.title, total: statuses.length, open: statuses.filter(value => !spec.done.includes(value)).length, counts };
}
// input: people [{id, status, added}], marks, journal, catalog, facets, proposals и contacts (массивы статусов или null), now.
function teamStatsCompute_(input) {
  const now = input.now, today = teamStatsDay_(now), week = teamStatsMonday_(today);
  const people = input.people.filter(p => TeamCore.id(p.id));
  const known = new Set(people.map(p => p.id));
  const marks = [...new Map(input.marks.filter(m => known.has(m.participantId)).map(m => [TeamCore.identity(m), m])).values()];
  const changes = input.journal.filter(j => j.status === 'готово' && j.changed && known.has(j.participantId) && Number.isFinite(j.at))
    .sort((a, b) => a.at - b.at);
  const distinct = rows => new Set(rows.map(row => row.participantId)).size;
  const period = from => changes.filter(row => teamStatsDay_(row.at) >= from && teamStatsDay_(row.at) <= today);

  const everMarked = new Set([...marks, ...changes.filter(row => row.state === 'поставить')].map(row => row.participantId));
  const days = new Map();
  for (const row of changes) {
    if (!days.has(row.participantId)) days.set(row.participantId, new Set());
    days.get(row.participantId).add(teamStatsDay_(row.at));
  }

  const daily = Array.from({ length: 30 }, (_, i) => {
    const day = today - 29 + i, rows = changes.filter(row => teamStatsDay_(row.at) === day);
    return { label: teamStatsDate_(day), changes: rows.length, people: distinct(rows) };
  });
  const weekly = Array.from({ length: 12 }, (_, i) => {
    const start = week - 7 * (11 - i);
    const inside = at => Number.isFinite(at) && teamStatsDay_(at) >= start && teamStatsDay_(at) < start + 7;
    const rows = changes.filter(row => inside(row.at));
    return { label: 'с ' + teamStatsDate_(start), changes: rows.length, people: distinct(rows),
      joined: people.filter(p => inside(p.added)).length };
  });

  // Пара «участник — забег»: несколько купленных дистанций одного забега считаются один раз.
  const pair = row => row.participantId + ':' + row.raceId;
  const wantMarks = new Map(marks.filter(m => m.kind === 'хочу').map(m => [pair(m), m]));
  const runMarks = new Map();
  for (const m of marks.filter(m => m.kind === 'купил')) {
    const prior = runMarks.get(pair(m));
    if (!prior || m.updatedAt < prior.updatedAt) runMarks.set(pair(m), m);
  }
  // Как на сайте: купивший не числится среди «Хотят».
  const wantOnly = [...wantMarks].filter(([key]) => !runMarks.has(key)).map(([, mark]) => mark);
  const runs = [...runMarks.values()];

  // Переход: «Хочу» поставлено раньше покупки того же забега (по журналу или по действующим отметкам).
  const wanted = new Set(), converted = new Set(), everWanted = new Set();
  for (const row of changes.filter(row => row.state === 'поставить')) {
    if (row.kind === 'хочу') { wanted.add(pair(row)); everWanted.add(row.participantId); }
    else if (row.kind === 'купил' && wanted.has(pair(row))) converted.add(row.participantId);
  }
  for (const [key, want] of wantMarks) {
    everWanted.add(want.participantId);
    const run = runMarks.get(key);
    if (run && want.updatedAt <= run.updatedAt) converted.add(want.participantId);
  }
  const removed = changes.filter(row => row.state === 'снять');

  const names = new Map((input.catalog?.races || []).map(race => [race.id, race.name]));
  const raceName = id => names.get(id) || 'Забег № ' + id + (input.catalog ? ' (нет в календаре)' : '');
  const races = new Map();
  const count = (rows, field) => {
    for (const row of rows) {
      if (!races.has(row.raceId)) races.set(row.raceId, { id: row.raceId, want: 0, run: 0 });
      races.get(row.raceId)[field]++;
    }
  };
  count(wantOnly, 'want');
  count(runs, 'run');
  const list = [...races.values()].map(race => ({ ...race, name: raceName(race.id) }));
  const order = (a, b) => a.name.localeCompare(b.name, 'ru') || a.id - b.id;
  const top = field => list.filter(race => race[field]).sort((a, b) => b[field] - a[field] || order(a, b)).slice(0, 10);
  // Хотят или купили: группы «хочу без покупки» и «купили» не пересекаются, поэтому людей ровно want + run.
  const interest = list.filter(race => race.want + race.run).sort((a, b) => (b.want + b.run) - (a.want + a.run) || order(a, b)).slice(0, 10);
  const together = list.filter(race => race.want + race.run >= 2)
    .sort((a, b) => (b.want + b.run) - (a.want + a.run) || order(a, b));

  const facet = id => {
    const value = input.facets?.races?.[id];
    return Array.isArray(value) ? value : [];
  };
  const split = (label, fixed) => {
    const groups = new Map(fixed.map(name => [name, { name, want: 0, run: 0 }]));
    for (const [rows, field] of [[wantOnly, 'want'], [runs, 'run']]) {
      for (const row of rows) {
        const name = label(facet(row.raceId)) || TEAM_STATS_UNKNOWN;
        if (!groups.has(name)) groups.set(name, { name, want: 0, run: 0 });
        groups.get(name)[field]++;
      }
    }
    return [...groups.values()];
  };

  return {
    now,
    people: { total: people.length, enabled: people.filter(p => p.status === 'да').length,
      pending: people.filter(p => p.status === 'ожидает').length,
      disabled: people.filter(p => p.status !== 'да' && p.status !== 'ожидает').length,
      silent: people.filter(p => !everMarked.has(p.id)).length },
    activity: { changes: changes.length, people: days.size,
      changes7: period(today - 6).length, people7: distinct(period(today - 6)),
      changes30: period(today - 29).length, people30: distinct(period(today - 29)),
      returned: [...days.values()].filter(set => set.size > 1).length },
    daily, weekly,
    marks: { want: wantMarks.size, wantOnly: wantOnly.length, wantBought: wantMarks.size - wantOnly.length,
      run: runs.length, runDistances: marks.filter(m => m.kind === 'купил').length,
      converted: converted.size, everWanted: everWanted.size,
      removedWant: removed.filter(row => row.kind === 'хочу').length,
      removedRun: removed.filter(row => row.kind === 'купил').length,
      removed30: removed.filter(row => teamStatsDay_(row.at) >= today - 29).length },
    topInterest: interest, topWant: top('want'), topRun: top('run'), together,
    months: split(value => TEAM_STATS_MONTHS[value[0] - 1], TEAM_STATS_MONTHS),
    regions: split(value => value[1], []).sort((a, b) => (b.want + b.run) - (a.want + a.run) || a.name.localeCompare(b.name, 'ru')),
    kinds: split(value => TEAM_STATS_KINDS[value[2]], Object.values(TEAM_STATS_KINDS).slice(0, 4)),
    queues: ['proposals', 'contacts'].map(name => ({ name: TEAM_STATS_QUEUES[name].title, data: teamStatsQueue_(name, input[name]) })),
    catalogMissing: !input.catalog, facetsMissing: !input.facets
  };
}
// Всё содержимое листа одной таблицей из четырёх столбцов и описания графиков по её строкам.
function teamStatsLayout_(stats) {
  const rows = [], headings = [], headers = [], charts = [];
  const add = (...cells) => { rows.push([0, 1, 2, 3].map(i => cells[i] ?? '')); return rows.length; };
  const section = title => { if (rows.length) add(); headings.push(add(title)); };
  const table = (columns, data, empty) => {
    const head = add(...columns);
    headers.push(head);
    for (const row of data.length ? data : [[empty || 'Пока нет данных', 0, 0, 0].slice(0, columns.length)]) add(...row);
    return { row: head, size: rows.length - head + 1 };
  };
  const part = (name, value, total) => [name, value, total, total ? Math.round(value / total * 100) + ' %' : '—'];
  const chart = (type, title, range, columns, options) => charts.push({ type, title, row: range.row, size: range.size, columns, options: options || {} });
  const stamp = new Date(stats.now + TEAM_STATS_MSK).toISOString();
  const p = stats.people, a = stats.activity, m = stats.marks;

  section(TEAM_STATS_TITLE);
  add('Обновлено (по Москве)', stamp.slice(8, 10) + '.' + stamp.slice(5, 7) + '.' + stamp.slice(0, 4) + ' ' + stamp.slice(11, 16));
  add('Считаются действия участников (отметки), а не посещения сайта. Лист перезаписывается при обновлении.');
  if (stats.catalogMissing) add('Внимание: каталог забегов сейчас недоступен — вместо названий номера. Обновите позже.');
  else if (stats.facetsMissing) add('Внимание: сведения о месяце, регионе и типе трассы недоступны. Остальные цифры верны.');

  section('Участники');
  headers.push(add('Показатель', 'Количество', 'Из скольких', 'Доля'));
  add('Всего участников', p.total);
  add(...part('Доступ включён', p.enabled, p.total));
  add(...part('Ждут одобрения', p.pending, p.total));
  add(...part('Доступ отключён', p.disabled, p.total));
  add(...part('Ни разу не поставили отметку', p.silent, p.total));

  section('Активность (дни по Москве, сегодня включён)');
  headers.push(add('Показатель', 'Количество', 'Из скольких', 'Доля'));
  add('Изменений отметок за всё время', a.changes);
  add('Изменений за 7 дней', a.changes7);
  add('Изменений за 30 дней', a.changes30);
  add(...part('Меняли отметки за всё время', a.people, p.total));
  add(...part('Меняли отметки за 7 дней', a.people7, p.total));
  add(...part('Меняли отметки за 30 дней', a.people30, p.total));
  add(...part('Возвращались в другой день (из менявших отметки)', a.returned, a.people));

  section('Отметки сейчас (один участник и один забег — одна отметка)');
  headers.push(add('Показатель', 'Количество', 'Из скольких', 'Доля'));
  add('«Хочу пробежать» без покупки', m.wantOnly);
  add('«Купил слот»', m.run);
  add('Купленных дистанций', m.runDistances);
  add(...part('«Хочу», по которым уже куплен слот', m.wantBought, m.want));
  add(...part('Участники, перешедшие от «Хочу» к покупке', m.converted, m.everWanted));
  add('Снято «Хочу» за всё время', m.removedWant);
  add('Снято покупок за всё время', m.removedRun);
  add('Снято отметок за 30 дней', m.removed30);

  section('Топ-10 по «Хочу» или покупке');
  const topInterest = table(['Забег', 'Всего участников', 'Хотят', 'Купили'], stats.topInterest.map(r => [r.name, r.want + r.run, r.want, r.run]), 'Пока нет отметок');
  chart('BAR', 'Топ-10 забегов по «Хочу» или покупке, участников', topInterest, [1, 2]);
  section('Топ-10 по «Хочу» (без тех, кто уже купил слот)');
  const topWant = table(['Забег', 'Хотят'], stats.topWant.map(r => [r.name, r.want]), 'Пока нет отметок');
  chart('BAR', 'Топ-10 забегов по «Хочу пробежать», участников', topWant, [1, 2]);
  section('Топ-10 по покупкам');
  const topRun = table(['Забег', 'Купили'], stats.topRun.map(r => [r.name, r.run]), 'Пока нет покупок');
  chart('BAR', 'Топ-10 забегов по купленным слотам, участников', topRun, [1, 2]);
  section('Забеги, где отметились двое и больше');
  table(['Забег', 'Всего участников', 'Хотят', 'Купили'], stats.together.map(r => [r.name, r.want + r.run, r.want, r.run]), 'Пока таких нет');

  section('По месяцам забега');
  const months = table(['Месяц', 'Хотят', 'Купили'], stats.months.map(g => [g.name, g.want, g.run]));
  chart('COLUMN', 'Отметки по месяцам забегов', months, [1, 2, 3]);
  section('По типу трассы');
  const kinds = table(['Тип трассы', 'Хотят', 'Купили'], stats.kinds.map(g => [g.name, g.want, g.run]));
  chart('COLUMN', 'Отметки по типу трассы', kinds, [1, 2, 3]);
  section('По регионам');
  table(['Регион или страна', 'Хотят', 'Купили'], stats.regions.map(g => [g.name, g.want, g.run]), 'Пока нет отметок');

  section('По дням, последние 30');
  const daily = table(['День', 'Изменений отметок', 'Участников'], stats.daily.map(d => [d.label, d.changes, d.people]));
  chart('COLUMN', 'Изменения отметок по дням', daily, [1, 2]);
  section('По неделям, последние 12 (неделя с понедельника)');
  const weekly = table(['Неделя', 'Активных участников', 'Новых участников', 'Изменений отметок'],
    stats.weekly.map(w => [w.label, w.people, w.joined, w.changes]));
  chart('COLUMN', 'Активные и новые участники по неделям', weekly, [1, 2, 3]);

  for (const queue of stats.queues) {
    section(queue.name);
    if (!queue.data) { add('Листа нет: этот приём не включён.'); continue; }
    headers.push(add('Статус', 'Количество'));
    for (const row of queue.data.counts) add(...row);
    add('Всего', queue.data.total);
    add('Ещё не разобрано', queue.data.open);
  }
  // Порядок создания: 0 хочу-или-покупка, 1 хочу, 2 покупки, 3 месяцы, 4 трасса, 5 дни, 6 недели.
  // На экране: дни и недели, новый топ, прежние топы, затем разрезы.
  const sequence = [5, 6, 0, 1, 2, 3, 4];
  return { rows, headings, headers, charts: sequence.map(i => charts[i]) };
}

// ---- Чтение таблицы и каталога. ----

function teamStatsStatuses_(book, name) {
  const sheet = book.getSheetByName(TEAM_SHEETS[name][0]);
  if (!sheet) return null;
  const last = sheet.getLastRow();
  if (last < 2) return [];
  // Только номер и статус: тексты, ники и контакты не читаются.
  const ids = sheet.getRange(2, 1, last - 1, 1).getValues();
  const statuses = sheet.getRange(2, TEAM_STATS_QUEUES[name].column, last - 1, 1).getValues();
  return statuses.filter((_, i) => ids[i][0] !== '').map(row => String(row[0]));
}
function teamStatsDownload_(url) {
  try {
    const response = UrlFetchApp.fetch(url, { muteHttpExceptions: true, followRedirects: true });
    return response.getResponseCode() === 200 ? JSON.parse(response.getContentText()) : null;
  } catch (_) { return null; }
}
// Своя загрузка: общий кэш каталога и паузу между попытками, которые использует запись отметок, не трогаем.
function teamStatsCatalog_(config) {
  if (config.mode === 'test') return { catalog: teamTestCatalog_(), facets: null };
  if (!/^https:\/\/[^\s?#]+\/races\.json$/.test(config.catalogUrl)) return { catalog: null, facets: null };
  let catalog = null;
  try { catalog = TeamCore.catalog(teamStatsDownload_(config.catalogUrl)); } catch (_) {}
  const facets = teamStatsDownload_(config.catalogUrl.replace(/races\.json$/, 'race-facets.json'));
  return { catalog, facets: facets && facets.version === 1 && facets.races ? facets : null };
}
function teamStatsRead_(config, book) {
  const mode = teamStoreMode_();
  // Быстрый режим: сначала свойства, потом журнал. Перенос между ними даст повтор, но не пропажу.
  const records = mode === 'fast' ? teamFastRecords_(teamProps_().getProperties()).map(item => item.record) : null;
  const marks = records ? records.flatMap(r => r.marks) : teamMarks_(book);
  const entries = new Map();
  for (const entry of [...(records ? records.flatMap(r => r.logs) : []), ...teamJournal_(book)]) {
    entries.set(entry.participantId + ':' + entry.requestId, entry);
  }
  return {
    people: teamRows_(book, 'people').map(r => ({ id: r[0], status: r[3], added: r[4] === '' ? NaN : new Date(r[4]).getTime() })),
    marks, journal: [...entries.values()],
    proposals: teamStatsStatuses_(book, 'proposals'), contacts: teamStatsStatuses_(book, 'contacts'),
    ...teamStatsCatalog_(config), now: Date.now()
  };
}

// ---- Запись листа и графики. ----

function teamStatsSheet_(book) {
  let sheet = book.getSheetByName(TEAM_STATS_SHEET);
  if (!sheet) return book.insertSheet(TEAM_STATS_SHEET);
  if (sheet.getLastRow() && sheet.getRange(1, 1).getValues()[0][0] !== TEAM_STATS_TITLE) {
    throw teamStatsProblem_('Лист «' + TEAM_STATS_SHEET + '» уже занят другими данными. Переименуйте его и повторите.');
  }
  return sheet;
}
function teamStatsRender_(book, layout) {
  const sheet = teamStatsSheet_(book);
  for (const chart of sheet.getCharts()) sheet.removeChart(chart);
  sheet.clear();
  teamEnsureRows_(sheet, layout.rows.length);
  // Текстовый формат до записи: «07.12» не превращается в число, а название забега — в формулу.
  sheet.getRange(1, 1, layout.rows.length, 1).setNumberFormat('@');
  sheet.getRange(2, 2).setNumberFormat('@');
  const safe = value => typeof value === 'string' && /^[=+\-@']/.test(value) ? "'" + value : value;
  sheet.getRange(1, 1, layout.rows.length, 4).setValues(layout.rows.map(row => row.map(safe)));
  for (const row of layout.headings) sheet.getRange(row, 1).setFontWeight('bold').setFontSize(row === 1 ? 16 : 13);
  for (const row of layout.headers) sheet.getRange(row, 1, 1, 4).setFontWeight('bold').setBackground('#eeeeee');
  sheet.setColumnWidth(1, 360);
  for (const column of [2, 3, 4]) sheet.setColumnWidth(column, 130);
  layout.charts.forEach((spec, index) => {
    let builder = sheet.newChart().setChartType(Charts.ChartType[spec.type]);
    for (const column of spec.columns) builder = builder.addRange(sheet.getRange(spec.row, column, spec.size, 1));
    builder = builder.setNumHeaders(1).setPosition(2 + index * 19, 6, 0, 0)
      .setOption('title', spec.title).setOption('width', 720).setOption('height', 360)
      .setOption('legend', { position: spec.columns.length > 2 ? 'top' : 'none' });
    if (spec.type === 'BAR') builder = builder.setOption('chartArea', { left: 280 });
    sheet.insertChart(builder.build());
  });
  const description = 'Забеги: статистика';
  const protection = sheet.getProtections(SpreadsheetApp.ProtectionType.SHEET).find(p => p.getDescription() === description) ||
    sheet.protect().setDescription(description);
  protection.setWarningOnly(true);
  SpreadsheetApp.flush();
}

// ---- Действия владельца и таймер. ----

function teamStatsProblem_(message) { const error = new Error(message); error.statsMessage = message; return error; }
function teamStatsMessage_(error) {
  if (error && error.statsMessage) return error.statsMessage;
  if (error && error.code === 'busy') return 'Хранилище отметок сейчас переключается. Повторите позже.';
  if (error && error.code === 'not_configured') return 'Не найден нужный лист или настройка. Проверьте листы «Участники», «Отметки», «Журнал» и выполненную установку.';
  return 'Не удалось собрать статистику. Отметки участников и сайт продолжают работать. Повторите позже.';
}
function teamStatsBuild_() {
  // Блокировка документа, а не скрипта: ждут друг друга только два обновления статистики.
  const lock = LockService.getDocumentLock();
  if (!lock.tryLock(1000)) throw teamStatsProblem_('Статистика уже обновляется. Подождите минуту.');
  try {
    const config = teamConfig_(), book = teamBook_(config);
    teamStatsRender_(book, teamStatsLayout_(teamStatsCompute_(teamStatsRead_(config, book))));
  } finally { lock.releaseLock(); }
}
function teamStatsNotify_(message) {
  try { SpreadsheetApp.getUi().alert(message); } catch (_) { console.log(message); }
  return message;
}
function refreshTeamStats() {
  try {
    teamStatsBuild_();
    return teamStatsNotify_('Статистика обновлена: вкладка «' + TEAM_STATS_SHEET + '».');
  } catch (error) { return teamStatsNotify_(teamStatsMessage_(error)); }
}
// Таймер: сбой не шлёт письмо каждый день, прежние цифры и их дата остаются на листе.
function refreshTeamStatsDaily() {
  try { teamStatsBuild_(); } catch (error) { console.log(teamStatsMessage_(error)); }
}
function teamStatsTriggers_() {
  return ScriptApp.getProjectTriggers().filter(t => t.getHandlerFunction() === 'refreshTeamStatsDaily');
}
function enableTeamStatsDaily() {
  const triggers = teamStatsTriggers_();
  if (!triggers.length) ScriptApp.newTrigger('refreshTeamStatsDaily').timeBased().atHour(7).everyDays(1).inTimezone('Europe/Moscow').create();
  for (const duplicate of triggers.slice(1)) ScriptApp.deleteTrigger(duplicate);
  return teamStatsNotify_('Ежедневное обновление статистики включено: между 07:00 и 08:00 по Москве.');
}
function disableTeamStatsDaily() {
  for (const trigger of teamStatsTriggers_()) ScriptApp.deleteTrigger(trigger);
  return teamStatsNotify_('Ежедневное обновление статистики выключено. Вкладка и данные сохранены.');
}
