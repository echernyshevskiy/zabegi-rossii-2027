// Только ручной отчёт владельца. В публичном API нет операций пилота и новой аналитики нет.
function teamPilotBook_() {
  const config=teamConfig_(),book=SpreadsheetApp.getActiveSpreadsheet();
  if (!book||book.getId()!==config.bookId) throw Error('Откройте рабочую таблицу календаря.');
  return book;
}
function setupTeamPilot() {
  return teamLocked_(function () {
    const book=teamPilotBook_(),name='Пилот команды';
    const sheet=book.getSheetByName(name)||book.insertSheet(name);
    if (!sheet.getLastRow()) sheet.getRange(1,1,19,2).setValues([
      ['Пилот команды','Настройки и результаты'],['Шаг: 1 или 2','1'],
      ['Начало: ГГГГ-ММ-ДД (Москва)',''],['Конец включительно: ГГГГ-ММ-ДД (Москва)',''],
      ['Номер тестового старта: только шаг 1',''],['Номера участников через запятую: шаг 1 — 3–5 человек',''],['',''],
      ['Участников в выбранной группе',''],['Поставили первую отметку в периоде',''],['Изменили отметку в другой день',''],
      ['Фактических изменений в периоде',''],['Отчёт обновлён',''],['',''],
      ['Помогло найти компанию: да',0],['Помогло найти компанию: частично',0],['Помогло найти компанию: нет',0],
      ['Ответивших на опрос (заполняет владелец)',0],['Замечания участников',''],['Решение владельца по итогам шага','']]);
    else if (sheet.getRange(1,1).getValues()[0][0]!=='Пилот команды') throw Error('Проверьте лист «Пилот команды». Данные не изменены.');
    sheet.setFrozenRows(1);sheet.getRange(1,1,1,2).setFontWeight('bold');
    sheet.getRange(3,2,4,1).setNumberFormat('@');sheet.getRange(12,2).setNumberFormat('dd.mm.yyyy hh:mm:ss');
    const description='Забеги: отчёт пилота';
    const protection=sheet.getProtections(SpreadsheetApp.ProtectionType.SHEET).find(p=>p.getDescription()===description)||sheet.protect().setDescription(description);
    protection.setWarningOnly(true);protection.setUnprotectedRanges([sheet.getRange(2,2,5,1),sheet.getRange(14,2,6,1)]);
    SpreadsheetApp.flush();return 'Лист пилота готов. Заполните период и группу; затем обновите отчёт через меню «Забеги».';
  });
}
function teamPilotSettings_(values) {
  const step=Number(values[0]),race=String(values[3]).trim(),cohort=String(values[4]).trim();
  function day(value) {
    if (typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value)) throw Error('Укажите даты текстом ГГГГ-ММ-ДД.');
    const stamp=Date.parse(value+'T00:00:00+03:00');
    if (!Number.isFinite(stamp)||new Date(stamp+10800000).toISOString().slice(0,10)!==value) throw Error('Некорректная дата пилота.');
    return stamp;
  }
  const start=day(values[1]),end=day(values[2])+86400000;
  if (![1,2].includes(step)||end<=start) throw Error('Проверьте шаг и порядок дат пилота.');
  const ids=cohort?cohort.split(',').map(value=>Number(value.trim())):[];
  if (ids.some(id=>!TeamCore.id(id))||new Set(ids).size!==ids.length) throw Error('Укажите разные номера участников через запятую.');
  if (step===1&&(!/^[1-9]\d*$/.test(race)||!TeamCore.id(Number(race))||ids.length<3||ids.length>5)) throw Error('Для шага 1 нужны номер старта и 3–5 номеров участников.');
  if (step===2&&(cohort||race)) throw Error('Для шага 2 очистите номер старта и состав группы: участвует вся команда, весь календарь.');
  if (step===2&&(end-start<21*86400000||end-start>28*86400000)) throw Error('Шаг 2 планируется на 21–28 дней включительно.');
  return {step,start,end,raceId:step===1?Number(race):null,ids};
}
function teamPilotSignals_(settings,journal) {
  const first=new Map(),returned=new Set();let changes=0;
  const selected=new Set(settings.ids);
  const rows=journal.filter(row=>row.status==='готово'&&row.changed&&row.at>=settings.start&&row.at<settings.end&&
    (settings.raceId===null||row.raceId===settings.raceId)&&(!selected.size||selected.has(row.participantId)))
    .sort((a,b)=>a.at-b.at);
  for (const row of rows) {
    changes++;
    const day=new Date(row.at+10800000).toISOString().slice(0,10);
    if (!first.has(row.participantId)&&row.state==='поставить') first.set(row.participantId,day);
    else if (first.has(row.participantId)&&day>first.get(row.participantId)) returned.add(row.participantId);
  }
  return {first:first.size,returned:returned.size,changes};
}
function refreshTeamPilotReport() {
  return teamLocked_(function () {
    const book=teamPilotBook_(),sheet=book.getSheetByName('Пилот команды');
    if (!sheet) throw Error('Сначала выполните setupTeamPilot.');
    const settings=teamPilotSettings_(sheet.getRange(2,2,5,1).getValues().map(row=>row[0]));
    const people=teamPeople_(book),known=new Set(people.filter(p=>TeamCore.id(p.id)).map(p=>p.id));
    if (settings.ids.some(id=>!known.has(id))) throw Error('В группе есть неизвестный номер участника.');
    const result=teamPilotSignals_(settings,teamJournal_(book));
    const count=settings.ids.length||known.size;
    sheet.getRange(8,2,5,1).setValues([[count],[result.first],[result.returned],[result.changes],[new Date()]]);
    SpreadsheetApp.flush();return 'Отчёт пилота обновлён. Опрос и замечания заполняет владелец.';
  });
}
