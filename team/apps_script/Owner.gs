// Подготовку запускают в редакторе. Выдачу ссылки — только из меню таблицы.
function setupTeam() {
  return teamLocked_(function () {
    const p = teamProps_();
    const salt = p.getProperty('TEAM_SALT');
    if (!salt || salt.length < 24 || salt.length > 200 || salt !== salt.trim()) {
      throw new Error('В настройках проекта задайте TEAM_SALT: случайную строку длиной 24–200 символов.');
    }
    const pin = teamHash_(salt, 'salt-check');
    if (p.getProperty('TEAM_SALT_FINGERPRINT') && p.getProperty('TEAM_SALT_FINGERPRINT') !== pin) {
      throw new Error('Соль изменилась. Верните прежнее значение TEAM_SALT: иначе личные ссылки перестанут работать.');
    }
    const book = SpreadsheetApp.getActiveSpreadsheet();
    if (!book) throw new Error('Откройте Apps Script через «Расширения» в рабочей тестовой таблице.');
    if (p.getProperty('TEAM_SPREADSHEET_ID') && p.getProperty('TEAM_SPREADSHEET_ID') !== book.getId()) {
      throw new Error('Скрипт уже связан с другой таблицей. Используйте отдельный проект для новой таблицы.');
    }
    for (const type of Object.keys(TEAM_SHEETS)) {
      if (type === 'contacts') continue;
      if (type === 'proposals') { teamSetupProposals_(book); continue; }
      const [name, headers] = TEAM_SHEETS[type];
      let sheet = book.getSheetByName(name);
      if (!sheet) sheet = book.insertSheet(name);
      if (sheet.getLastRow() === 0) sheet.getRange(1, 1, 1, headers.length).setValues([headers]);
      else if (JSON.stringify(sheet.getRange(1, 1, 1, headers.length).getValues()[0]) !== JSON.stringify(headers)) {
        throw new Error('Другие заголовки листа «' + name + '». Данные не удалены; проверьте структуру.');
      }
      sheet.setFrozenRows(1);
      sheet.getRange(1, 1, 1, headers.length).setFontWeight('bold');
      const description = 'Забеги: защита от случайной правки';
      let protection = sheet.getProtections(SpreadsheetApp.ProtectionType.SHEET).find(item => item.getDescription() === description);
      if (!protection) protection = sheet.protect().setDescription(description);
      protection.setWarningOnly(true);
      const count = sheet.getMaxRows() - 1;
      if (type === 'people') {
        protection.setUnprotectedRanges([sheet.getRange(2, 2, count, 1), sheet.getRange(2, 4, count, 1)]);
        sheet.getRange(2, 4, count, 1).setDataValidation(SpreadsheetApp.newDataValidation()
          .requireValueInList(['да', 'нет', 'ожидает'], true).setAllowInvalid(false).build());
        sheet.getRange(2, 5, count, 2).setNumberFormat('dd.mm.yyyy hh:mm:ss');
      } else if (type === 'points') {
        protection.setUnprotectedRanges([sheet.getRange(2, 1, count, headers.length)]);
        sheet.getRange(2, 7, count, 1).setDataValidation(SpreadsheetApp.newDataValidation()
          .requireValueInList(['да', 'нет'], true).setAllowInvalid(false).build());
      } else protection.setUnprotectedRanges([]);
      if (type === 'marks') sheet.getRange(2, 5, count, 1).setNumberFormat('dd.mm.yyyy hh:mm:ss');
      if (type === 'journal') sheet.getRange(2, 7, count, 1).setNumberFormat('dd.mm.yyyy hh:mm:ss');
    }
    const overview = teamSheet_(book, 'overview');
    // Одноаргументные формулы без разделителей: работают и в русской локали таблицы.
    const metrics = [
      ['Участников всего', "=COUNTA('Участники'!B2:B)"],
      ['Участников хотя бы с одной отметкой', '=SUMPRODUCT((\'Участники\'!A2:A1000<>"")*(COUNTIF(\'Отметки\'!B2:B,\'Участники\'!A2:A1000)>0))'],
      ['Изменений отметок за последние 7 дней', '=SUMPRODUCT((\'Журнал\'!G2:G>=NOW()-7)*(\'Журнал\'!I2:I="готово")*(\'Журнал\'!J2:J="да"))'],
      ['Действующих отметок «хочу»', '=SUMPRODUCT((\'Отметки\'!C2:C="хочу")*1)'],
      ['Действующих отметок «купил»', '=SUMPRODUCT((\'Отметки\'!C2:C="купил")*1)']
    ];
    overview.getRange(2, 1, metrics.length, 1).setValues(metrics.map(m => [m[0]]));
    // COUNTIF имеет два аргумента; разделитель выбирается по локали.
    const locale = book.getSpreadsheetLocale();
    const semicolon = /^(ru|uk|be|de|fr|it|es|pt|pl|nl|tr|fi|sv|da|no|cs|sk|hu|ro|bg|el|et|lv|lt)(_|$)/i.test(locale);
    overview.getRange(2, 2, metrics.length, 1).setFormulas(metrics.map(m => [semicolon ? m[1].replaceAll(',', ';') : m[1]]));
    p.setProperties({ TEAM_SPREADSHEET_ID: book.getId(), TEAM_SALT_FINGERPRINT: pin,
      TEAM_MODE: p.getProperty('TEAM_MODE') || 'test',
      TEAM_SITE_URL: p.getProperty('TEAM_SITE_URL') || 'https://echernyshevskiy.github.io/zabegi-rossii-2027/' });
    teamInvalidate_();
    SpreadsheetApp.flush();
    return 'Таблица готова. Обновите вкладку таблицы, чтобы появилось меню «Забеги».';
  });
}
function onOpen() {
  SpreadsheetApp.getUi().createMenu('Забеги').addItem('Выдать ссылку', 'issueTeamLink')
    .addItem('Создать ссылку-приглашение', 'createTeamInvitation')
    .addItem('Закрыть приглашение', 'closeTeamInvitation')
    .addItem('Проверить вступление тестовым участником', 'runTeamJoinAcceptance')
    .addItem('Одобрить выбранных', 'approveSelectedTeamParticipants')
    .addItem('Настроить уведомления о вступлении', 'setupTeamJoinNotifications')
    .addItem('Включить доступ участнику', 'enableTeamParticipant')
    .addItem('Отключить доступ участнику', 'disableTeamParticipant')
    .addItem('Включить быстрое хранилище', 'enableTeamFastStore')
    .addItem('Перенести журнал и отметки сейчас', 'syncTeamFastStore')
    .addItem('Проверить заполнение хранилища', 'showTeamFastStorageStatus')
    .addItem('Подтвердить предупреждение хранилища', 'acknowledgeTeamFastWarning')
    .addItem('Вернуться в режим таблицы', 'disableTeamFastStore')
    .addItem('Подготовить предложения забегов', 'setupTeamProposals')
    .addItem('Включить форму обращений гостей', 'setupTeamContacts')
    .addItem('Отключить форму обращений гостей', 'disableTeamContacts')
    .addItem('Передать проверенные обращения в GitHub', 'forwardSelectedTeamContacts')
    .addItem('Включить передачу заявок в GitHub', 'enableTeamProposalBridge')
    .addItem('Передать заявки в GitHub сейчас', 'syncTeamProposalIssues')
    .addItem('Отключить передачу заявок в GitHub', 'disableTeamProposalBridge')
    .addItem('Обновить списки точек поддержки', 'setupTeamSupportPoints')
    .addItem('Подготовить пилот команды', 'setupTeamPilot')
    .addItem('Обновить отчёт пилота', 'refreshTeamPilotReport')
    .addItem('Обновить статистику', 'refreshTeamStats')
    .addItem('Включить ежедневное обновление статистики', 'enableTeamStatsDaily')
    .addItem('Выключить ежедневное обновление статистики', 'disableTeamStatsDaily')
    .addItem('Создать лист «Мэрство»', 'setupTeamMayors')
    .addItem('Обновить сводку для сайта', 'refreshTeamSummary').addToUi();
  if(teamProps_().getProperty('TEAM_STORE')==='fast')showTeamFastStorageStatus();
}
function teamSetupProposals_(book) {
  const [name, headers] = TEAM_SHEETS.proposals;
  const sheet = book.getSheetByName(name) || book.insertSheet(name);
  if (!sheet.getLastRow()) sheet.getRange(1, 1, 1, headers.length).setValues([headers]);
  else if (JSON.stringify(sheet.getRange(1, 1, 1, headers.length).getValues()[0]) !== JSON.stringify(headers)) throw Error('Проверьте заголовки листа «Предложения забегов». Данные не изменены.');
  sheet.setFrozenRows(1);sheet.getRange(1, 1, 1, headers.length).setFontWeight('bold');
  const count = sheet.getMaxRows() - 1, description = 'Забеги: предложения — служебные поля';
  const protection = sheet.getProtections(SpreadsheetApp.ProtectionType.SHEET).find(p => p.getDescription() === description) || sheet.protect().setDescription(description);
  protection.setWarningOnly(true);protection.setUnprotectedRanges([sheet.getRange(2, 11, count, 2)]);
  sheet.getRange(2, 2, count, 1).setNumberFormat('dd.mm.yyyy hh:mm:ss');
  sheet.getRange(2, 11, count, 1).setDataValidation(SpreadsheetApp.newDataValidation()
    .requireValueInList(['Новое', 'На проверке', 'Добавлено', 'Отклонено'], true).setAllowInvalid(false).build());
}
function setupTeamProposals() {
  return teamLocked_(function () {
    const config = teamConfig_(), book = SpreadsheetApp.getActiveSpreadsheet();
    if (!book || book.getId() !== config.bookId) throw Error('Откройте рабочую таблицу календаря.');
    teamSetupProposals_(book);SpreadsheetApp.flush();
    return 'Лист «Предложения забегов» готов. Существующие данные сохранены.';
  });
}
function refreshTeamSummary() { teamInvalidate_(); }
function setupTeamSupportPoints() {
  return teamLocked_(function () {
    const config = teamConfig_(), book = SpreadsheetApp.getActiveSpreadsheet();
    if (!book || book.getId() !== config.bookId) throw Error('Откройте рабочую таблицу календаря.');
    const catalog = teamCatalog_(config, Date.now(), true);
    if (!catalog) throw Error('Каталог сейчас недоступен. Прежние списки и точки сохранены. Повторите позже.');
    teamWriteSupportLists_(book, catalog);teamSupportTrigger_();
    return 'Списки точек поддержки обновлены и дальше обновляются сами каждое утро. Пустая дистанция — точка для всего забега.';
  });
}
// Ежедневный запуск: новые старты сайта попадают в списки без кнопки. Каталог недоступен —
// прежние списки остаются, следующая попытка завтра; ошибка не шлёт владельцу письмо каждый день.
function refreshTeamSupportPointsDaily() {
  return teamLocked_(function () {
    const config = teamConfig_(), catalog = teamCatalog_(config, Date.now(), true);
    if (catalog) teamWriteSupportLists_(teamBook_(config), catalog);
  });
}
function teamSupportTrigger_() {
  const triggers = ScriptApp.getProjectTriggers().filter(t => t.getHandlerFunction() === 'refreshTeamSupportPointsDaily');
  if (!triggers.length) ScriptApp.newTrigger('refreshTeamSupportPointsDaily').timeBased().atHour(6).everyDays(1).inTimezone('Europe/Moscow').create();
  for (const duplicate of triggers.slice(1)) ScriptApp.deleteTrigger(duplicate);
}
function teamWriteSupportLists_(book, catalog) {
  const name = 'Каталог для точек', headers = ['Старты — выбор для столбца A', 'Дистанции — выбор для столбца B'];
  const list = book.getSheetByName(name) || book.insertSheet(name);
  if (list.getLastRow() && JSON.stringify(list.getRange(1, 1, 1, 2).getValues()[0]) !== JSON.stringify(headers)) throw Error('Проверьте заголовки листа «Каталог для точек». Данные не изменены.');
  const starts = [], distances = [];
  for (const race of catalog.races) {
    starts.push(race.id + ' · ' + race.name.replace(/[\r\n]/g, ' '));
    for (const distance of race.distances) distances.push(race.id + ' / ' + distance.id + ' · ' + race.name.replace(/[\r\n]/g, ' ') + ' · ' + distance.name.replace(/[\r\n]/g, ' '));
  }
  const length = Math.max(starts.length, distances.length, list.getLastRow() - 1, 1);
  teamEnsureRows_(list, length + 1);
  list.getRange(1, 1, 1, 2).setValues([headers]).setFontWeight('bold');list.setFrozenRows(1);
  list.getRange(2, 1, length, 2).setValues(Array.from({ length }, (_, i) => [starts[i] || '', distances[i] || '']));
  const description = 'Забеги: каталог для выбора точек';
  const protection = list.getProtections(SpreadsheetApp.ProtectionType.SHEET).find(p => p.getDescription() === description) || list.protect().setDescription(description);
  protection.setWarningOnly(true);protection.setUnprotectedRanges([]);
  const points = teamSheet_(book, 'points'), count = points.getMaxRows() - 1;
  // Старые числовые номера остаются допустимыми; новые строки удобнее выбирать по названию.
  points.getRange(2, 1, count, 1).setDataValidation(SpreadsheetApp.newDataValidation()
    .requireValueInRange(list.getRange(2, 1, starts.length, 1), true).setAllowInvalid(true).build());
  if (distances.length) points.getRange(2, 2, count, 1).setDataValidation(SpreadsheetApp.newDataValidation()
    .requireValueInRange(list.getRange(2, 2, distances.length, 1), true).setAllowInvalid(true).build());
  points.getRange(2, 7, count, 1).setDataValidation(SpreadsheetApp.newDataValidation()
    .requireValueInList(['да', 'нет'], true).setAllowInvalid(false).build());
  teamInvalidate_();SpreadsheetApp.flush();
}
function issueTeamLink() {
  // Получить UI ДО изменения ключа. При запуске из неподходящего контекста доступ не теряется.
  const ui = SpreadsheetApp.getUi();
  const link = teamLocked_(function () {
    const config = teamConfig_();
    const book = SpreadsheetApp.getActiveSpreadsheet();
    if (!book || book.getId() !== config.bookId) throw new Error('Откройте нужную таблицу и выберите строку участника.');
    const range = book.getActiveRange();
    if (!range || range.getSheet().getName() !== 'Участники' || range.getRow() < 2 || range.getNumRows() !== 1) {
      throw new Error('На листе «Участники» выберите одну строку с ником.');
    }
    const sheet = range.getSheet();
    const row = range.getRow();
    const data = sheet.getRange(row, 1, 1, 6).getValues()[0];
    const nick = teamJoinNick_(String(data[1]));
    if (sheet.getRange(row, 2).getFormula()) {
      throw new Error('Введите ник обычным текстом: от 1 до 40 символов.');
    }
    if (data[3] && !['да', 'ожидает'].includes(data[3])) throw new Error('Сначала поставьте «да» в колонке «Активен».');
    const people = teamPeople_(book);
    teamJoinUnique_(people, nick, row);
    let id = data[0];
    if (!id) {
      id = Math.max(Number(teamProps_().getProperty('TEAM_NEXT_PARTICIPANT_ID')) || 1,
        ...people.filter(p => TeamCore.id(p.id)).map(p => p.id + 1));
      teamProps_().setProperty('TEAM_NEXT_PARTICIPANT_ID', String(id + 1));
    }
    if (!TeamCore.id(id)) throw new Error('Некорректный номер участника. Не меняйте служебную колонку.');
    const site = teamProps_().getProperty('TEAM_SITE_URL');
    if (!/^https:\/\/[^\s?#]+\/$/.test(site)) throw new Error('TEAM_SITE_URL должен быть HTTPS-адресом календаря без # и параметров, с / на конце.');
    const key = (Utilities.getUuid() + Utilities.getUuid()).replaceAll('-', '').toLowerCase();
    const now = new Date();
    sheet.getRange(row, 1, 1, 6).setValues([[id, nick, teamHash_(key, config.salt), data[3] === 'ожидает' ? 'ожидает' : 'да', data[4] || now, now]]);
    SpreadsheetApp.flush();
    teamInvalidate_();
    return site + '#key=' + key;
  });
  // Только одна выдача; ни журналирования, ни сохранения исходного ключа.
  const escaped = link.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
  const html = HtmlService.createHtmlOutput('<p>Скопируйте личную ссылку и сохраните у себя. Повторно её показать нельзя — только выдать новую.</p>' +
    '<textarea readonly aria-label="Личная ссылка" style="width:100%;height:100px">' + escaped + '</textarea>' +
    '<p>Передавайте ссылку только её участнику. Если она потеряна или переслана — выдайте новую: прежняя перестанет работать.</p>')
    .setWidth(560).setHeight(280);
  ui.showModalDialog(html, 'Личная ссылка — показывается один раз');
}
