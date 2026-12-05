// Ручная приёмка владельцем: настоящая опубликованная версия и настоящая тестовая таблица.
// Только отдельный тестовый участник без отметок, только режим test.
function runTeamAcceptance() {
  const props = teamProps_();
  const key = props.getProperty('TEAM_CHECK_KEY_ONCE');
  props.deleteProperty('TEAM_CHECK_KEY_ONCE');
  const config = teamConfig_();
  if (config.mode !== 'test') throw new Error('Приёмку запускают только в TEAM_MODE=test.');
  const endpoint = props.getProperty('TEAM_WEB_APP_URL');
  if (!/^https:\/\/script\.google\.com\/macros\/s\/[\w-]+\/exec$/.test(endpoint || '')) {
    throw new Error('Укажите TEAM_WEB_APP_URL: адрес опубликованного веб-приложения /exec.');
  }
  if (!/^[a-f0-9]{64}$/.test(key || '')) throw new Error('Скопируйте ключ тестового участника из его ссылки в TEAM_CHECK_KEY_ONCE.');
  const book = teamBook_();
  const person = TeamCore.authenticate(teamPeople_(book), teamHash_(key, config.salt));
  if (!person.nick.startsWith('Тест') || teamMarks_(book).some(m => m.participantId === person.id)) {
    throw new Error('Нужен отдельный участник с ником, начинающимся с «Тест», без действующих отметок.');
  }
  const results = [];
  function check(name, value) {
    results.push({ проверка: name, результат: value ? 'успешно' : 'ОШИБКА' });
    if (!value) throw new Error('Не прошла проверка: ' + name);
  }
  function call(body, readKey) {
    let data;
    try {
      const url = body ? endpoint : endpoint + '?probe=' + Utilities.getUuid() + (readKey ? '&key=' + readKey : '');
      const response = UrlFetchApp.fetch(url, body ? { method: 'post', contentType: 'text/plain;charset=UTF-8',
        payload: JSON.stringify(body), muteHttpExceptions: true, followRedirects: true } :
        { muteHttpExceptions: true, followRedirects: true });
      if (response.getResponseCode() !== 200) throw new Error('http');
      data = JSON.parse(response.getContentText());
    } catch (_) { throw new Error('Нет JSON-ответа веб-приложения. Проверьте адрес, доступ «Все» и версию развертывания.'); }
    if (data.protocol !== TeamCore.protocol || (data.ok && data.mode !== 'test')) throw new Error('По адресу опубликована другая версия или другой режим скрипта.');
    return data;
  }
  function body(kind, state, distanceId) {
    const value = { protocol: TeamCore.protocol, key, requestId: Utilities.getUuid(), raceId: 900001, kind, state };
    if (distanceId) value.distanceId = distanceId;
    return value;
  }
  try {
    const publicRead = call();
    check('Чтение гостем без ников', publicRead.ok && !publicRead.me && !publicRead.own &&
      !JSON.stringify(publicRead.races).includes('"members"'));
    const who = call(null, key);
    check('Личный ключ узнаёт нужного участника', who.ok && who.me.id === person.id);
    check('Чужой неизвестный ключ отклонён', call({ ...body('хочу', 'поставить'), key: 'f'.repeat(64) }).error === 'invalid_key');
    check('Подмена владельца записи отклонена', call({ ...body('хочу', 'поставить'), participantId: person.id + 1 }).error === 'invalid_request');
    check('Неверный старт отклонён', call({ ...body('хочу', 'поставить'), raceId: 900002 }).error === 'invalid_race');
    check('Неверная дистанция отклонена', call(body('купил', 'поставить', 99)).error === 'invalid_distance');
    teamLocked_(function () { teamSheet_(book, 'people').getRange(person.row, 4).setValue('нет'); SpreadsheetApp.flush(); teamInvalidate_(); });
    check('Отключённый участник не пишет', call(body('хочу', 'поставить')).error === 'inactive');
    check('Отключённый участник не читает ники', call(null, key).error === 'inactive');
    teamLocked_(function () { teamSheet_(book, 'people').getRange(person.row, 4).setValue('да'); SpreadsheetApp.flush(); teamInvalidate_(); });
    const want = body('хочу', 'поставить');
    check('Постановка отметки', call(want).ok === true);
    check('Повтор постановки без второй записи', call(want).receipt.duplicate === true &&
      teamMarks_(book).filter(m => m.participantId === person.id).length === 1);
    check('Покупка первой дистанции', call(body('купил', 'поставить', 11)).ok === true);
    const bought = call(body('купил', 'поставить', 12));
    const race = bought.races && bought.races[900001];
    check('Покупатель только в «Купили», один раз', bought.ok && race &&
      !race.want.members.some(m => m.id === person.id) && race.run.members.filter(m => m.id === person.id).length === 1 &&
      race.distances[11].members.some(m => m.id === person.id) && race.distances[12].members.some(m => m.id === person.id));
    check('Снятие первой покупки', call(body('купил', 'снять', 11)).ok === true);
    const back = call(body('купил', 'снять', 12));
    check('После снятия всех покупок вернулся в «Хотят»', back.ok && back.races[900001].want.members.some(m => m.id === person.id));
    const remove = body('хочу', 'снять');
    check('Снятие «Хочу»', call(remove).ok === true);
    check('Повтор снятия безопасен', call(remove).receipt.duplicate === true);
    check('Старый повтор не отменяет новую правку', call(want).receipt.duplicate === true &&
      !teamMarks_(book).some(m => m.participantId === person.id));
    const stored = JSON.stringify(teamRows_(book, 'people')) + JSON.stringify(teamRows_(book, 'journal'));
    check('В таблице и журнале нет исходного ключа', !stored.includes(key));
  } finally {
    teamLocked_(function () {
      try {
        teamRecover_(book);
        for (const m of teamMarks_(book).filter(m => m.participantId === person.id)) {
          teamPersistMark_(book, { ...m, state: 'снять', at: Date.now() });
        }
      } finally {
        teamSheet_(book, 'people').getRange(person.row, 4).setValue('да');
        SpreadsheetApp.flush(); teamInvalidate_();
      }
    });
    console.log(JSON.stringify({ этап: 1, проверки: results }));
  }
  return results;
}
