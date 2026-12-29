// Лист «Мэрство»: владелец ведёт список мэров, сайт берёт из него только города и километры.
// Ники нужны только самому владельцу: наружу они не отдаются ни в списке, ни в тексте ошибок.
// Чтение не берёт общую блокировку и ничего не пишет: сохранение отметок от него не зависит.
var TEAM_MAYORS_SHEET = 'Мэрство';
var TEAM_MAYORS_HEADERS = ['Город', 'Страна', 'Ник', 'Км с картинки', 'Исправлено вручную (км)', 'Показывать (пусто = да)'];
var TEAM_MAYORS_FEED = 'mayors-v1';
// Город и страна — только по-русски: латинский ник, попавший не в ту колонку, не пройдёт.
var TEAM_MAYORS_NAME = /^[А-ЯЁ][А-ЯЁа-яё .’'()-]{0,59}$/;

function setupTeamMayors() {
  return teamLocked_(function () {
    const config = teamConfig_(), book = SpreadsheetApp.getActiveSpreadsheet();
    if (!book || book.getId() !== config.bookId) throw Error('Откройте рабочую таблицу календаря.');
    const sheet = book.getSheetByName(TEAM_MAYORS_SHEET) || book.insertSheet(TEAM_MAYORS_SHEET);
    const width = TEAM_MAYORS_HEADERS.length;
    if (!sheet.getLastRow()) sheet.getRange(1, 1, 1, width).setValues([TEAM_MAYORS_HEADERS]);
    else if (JSON.stringify(sheet.getRange(1, 1, 1, width).getValues()[0]) !== JSON.stringify(TEAM_MAYORS_HEADERS)) {
      throw Error('Другие заголовки листа «' + TEAM_MAYORS_SHEET + '». Данные не изменены.');
    }
    sheet.setFrozenRows(1);
    sheet.getRange(1, 1, 1, width).setFontWeight('bold');
    const count = sheet.getMaxRows() - 1;
    // Километры как текст: иначе «10.5» в русской таблице превращается в дату.
    sheet.getRange(2, 4, count, 2).setNumberFormat('@');
    sheet.getRange(2, 6, count, 1).setDataValidation(SpreadsheetApp.newDataValidation()
      .requireValueInList(['да', 'нет'], true).setAllowInvalid(false).build());
    SpreadsheetApp.flush();
    return 'Лист «' + TEAM_MAYORS_SHEET + '» готов. Существующие строки сохранены.';
  });
}

function teamMayorsNick_(value) {
  return String(value).trim().replace(/^@+/, '').toLowerCase().replaceAll('ё', 'е');
}

// Число или текст с запятой либо точкой. null — пусто, undefined — непонятное значение.
function teamMayorsKm_(value) {
  if (typeof value === 'number') return Number.isFinite(value) ? value : undefined;
  if (typeof value !== 'string') return undefined;
  const text = value.trim();
  if (!text) return null;
  return /^\d{1,5}([.,]\d{1,3})?$/.test(text) ? Number(text.replace(',', '.')) : undefined;
}

// Чистый разбор строк листа (без заголовка): показываемые города и ошибки с номерами строк.
function teamMayorsRows_(rows) {
  const nicks = new Set(rows.map(row => teamMayorsNick_(row[2])).filter(Boolean));
  const name = value => {
    const text = String(value).trim();
    return TEAM_MAYORS_NAME.test(text) && !nicks.has(teamMayorsNick_(text)) ? text : '';
  };
  const mayors = [], errors = [];
  rows.forEach(function (cells, index) {
    const row = index + 2;
    if (cells.every(value => String(value).trim() === '')) return;
    const city = name(cells[0]), country = name(cells[1]);
    const shown = String(cells[5]).trim().toLowerCase();
    const fail = problem => errors.push(city ? { row, problem, city } : { row, problem });
    if (shown === 'нет') return;
    if (shown && shown !== 'да') return fail('show');
    if (!city) return fail('city');
    if (!country) return fail('country');
    const km = teamMayorsKm_(String(cells[4]).trim() === '' ? cells[3] : cells[4]);
    if (km === undefined) return fail('km');
    mayors.push(km === null ? { row, city, country } : { row, city, country, km });
  });
  return { mayors, errors };
}

function teamMayorsFeed_() {
  const reply = { protocol: TeamCore.protocol, ok: true, feed: TEAM_MAYORS_FEED };
  const sheet = teamBook_(teamConfig_()).getSheetByName(TEAM_MAYORS_SHEET);
  if (!sheet) return { ...reply, problem: 'no_sheet' };
  const width = TEAM_MAYORS_HEADERS.length, last = sheet.getLastRow();
  const table = last ? sheet.getRange(1, 1, last, width).getValues() : [];
  if (!table.length) return { ...reply, problem: 'no_sheet' };
  if (JSON.stringify(table[0]) !== JSON.stringify(TEAM_MAYORS_HEADERS)) return { ...reply, problem: 'bad_headers' };
  return { ...reply, ...teamMayorsRows_(table.slice(1)) };
}
