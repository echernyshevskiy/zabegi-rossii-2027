// Ручная приёмка владельцем: настоящая опубликованная версия и настоящая тестовая таблица.
// Только отдельный тестовый участник без отметок; test или опубликованный каталог live.
function runTeamAcceptance() {
  if(teamStoreMode_()==='fast')throw Error('Эта приёмка проверяет немедленную запись листов и применяется только в режиме sheet. Для fast используйте приёмку SPEED-STAGE3.md.');
  const props = teamProps_();
  const key = props.getProperty('TEAM_CHECK_KEY_ONCE');
  props.deleteProperty('TEAM_CHECK_KEY_ONCE');
  const config = teamConfig_();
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
  const catalog = teamLocked_(function () { return teamCatalog_(config, Date.now()); });
  if (!catalog) throw new Error('Каталог недоступен. Приёмку нельзя засчитать по формату. Проверьте публикацию races.json и повторите после истечения часа с предыдущей попытки загрузки.');
  const target = catalog.races.find(r => r.distances.length >= 2);
  if (!target) throw new Error('Для приёмки нужен забег хотя бы с двумя дистанциями в каталоге.');
  const raceId = target.id, first = target.distances[0].id, second = target.distances[1].id;
  let badRace = 1, badDistance = 1;
  while (catalog.races.some(r => r.id === badRace)) badRace++;
  while (target.distances.some(d => d.id === badDistance)) badDistance++;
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
    if (data.protocol !== TeamCore.protocol || (data.ok && data.mode !== config.mode)) throw new Error('По адресу опубликована другая версия или другой режим скрипта.');
    if (config.mode === 'live' && data.ok && body && data.receipt.validation !== 'по каталогу') {
      throw new Error('Запись проверена только по формату: дождитесь загрузки настоящего каталога.');
    }
    return data;
  }
  function body(kind, state, distanceId) {
    const value = { protocol: TeamCore.protocol, key, requestId: Utilities.getUuid(), raceId, kind, state };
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
    check('Неверный старт отклонён', call({ ...body('хочу', 'поставить'), raceId: badRace }).error === 'invalid_race');
    check('Неверная дистанция отклонена', call(body('купил', 'поставить', badDistance)).error === 'invalid_distance');
    teamLocked_(function () { teamSheet_(book, 'people').getRange(person.row, 4).setValue('нет'); SpreadsheetApp.flush(); teamInvalidate_(); });
    check('Отключённый участник не пишет', call(body('хочу', 'поставить')).error === 'inactive');
    check('Отключённый участник не читает ники', call(null, key).error === 'inactive');
    teamLocked_(function () { teamSheet_(book, 'people').getRange(person.row, 4).setValue('да'); SpreadsheetApp.flush(); teamInvalidate_(); });
    const want = body('хочу', 'поставить');
    check('Постановка отметки', call(want).ok === true);
    check('Повтор постановки без второй записи', call(want).receipt.duplicate === true &&
      teamMarks_(book).filter(m => m.participantId === person.id).length === 1);
    check('Покупка первой дистанции', call(body('купил', 'поставить', first)).ok === true);
    const bought = call(body('купил', 'поставить', second));
    const race = bought.races && bought.races[raceId];
    check('Покупатель только в «Купили», один раз', bought.ok && race &&
      !race.want.members.some(m => m.id === person.id) && race.run.members.filter(m => m.id === person.id).length === 1 &&
      race.distances[first].members.some(m => m.id === person.id) && race.distances[second].members.some(m => m.id === person.id));
    check('Снятие первой покупки', call(body('купил', 'снять', first)).ok === true);
    const back = call(body('купил', 'снять', second));
    check('После снятия всех покупок вернулся в «Хотят»', back.ok && back.races[raceId].want.members.some(m => m.id === person.id));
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
    console.log(JSON.stringify({ этап: config.mode === 'test' ? 1 : 2, режим: config.mode, старт: raceId, проверки: results }));
  }
  return results;
}
