// Приглашения и вступление. Исходные секреты существуют только при однократной выдаче.
function teamJoinNick_(value) {
  if (typeof value !== 'string') TeamCore.fail('invalid_nick');
  const nick = value.trim();
  if (!nick || [...nick].length > 40 || /[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u206f]/.test(value) || /^[=']/.test(nick)) TeamCore.fail('invalid_nick');
  return nick;
}
function teamJoinNickId_(nick) { return nick.normalize('NFC').trim().toLowerCase().replaceAll('ё', 'е'); }
function teamJoinUnique_(people, nick, exceptRow) {
  if (people.some(p => p.row !== exceptRow && p.nick && teamJoinNickId_(p.nick) === teamJoinNickId_(nick))) TeamCore.fail('nick_taken');
}
function teamJoinSecret_() { return (Utilities.getUuid() + Utilities.getUuid()).replaceAll('-', '').toLowerCase(); }
function teamJoinSite_() {
  const site = teamProps_().getProperty('TEAM_SITE_URL');
  if (!/^https:\/\/[^\s?#]+\/$/.test(site || '')) TeamCore.fail('not_configured');
  return site;
}
function teamJoinOwnerBook_() {
  const config = teamConfig_(), book = SpreadsheetApp.getActiveSpreadsheet();
  if (!book || book.getId() !== config.bookId) throw Error('Откройте рабочую таблицу календаря.');
  teamJoinOwnerEmail_(book);
  return book;
}
function teamJoinOwnerEmail_(book) {
  const owner = book.getOwner(), email = owner && owner.getEmail();
  if (!email || email !== Session.getEffectiveUser().getEmail()) throw Error('Выполните действие под Google-аккаунтом владельца таблицы.');
  return email;
}
function createTeamInvitation() {
  const ui = SpreadsheetApp.getUi();
  const link = teamLocked_(function () {
    teamJoinOwnerBook_();
    const config = teamConfig_(), site = teamJoinSite_(), invite = teamJoinSecret_();
    const hash = teamHash_(invite, config.salt + ':join');
    teamProps_().setProperties({ TEAM_JOIN_HASH: hash,
      TEAM_JOIN_ADMISSIONS: JSON.stringify({ version: 1, hash, count: 0 }) });
    return site + '#join=' + invite;
  });
  const escaped = link.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
  ui.showModalDialog(HtmlService.createHtmlOutput('<p>Сохраните ссылку сейчас. Новое приглашение отменяет прежнее. Передавайте её только команде.</p>' +
    '<textarea readonly aria-label="Приглашение" style="width:100%;height:100px">' + escaped + '</textarea>')
    .setWidth(560).setHeight(240), 'Приглашение — показывается один раз');
}
function closeTeamInvitation() {
  return teamLocked_(function () {
    teamJoinOwnerBook_();teamProps_().deleteProperty('TEAM_JOIN_HASH');teamProps_().deleteProperty('TEAM_JOIN_ADMISSIONS');
    return 'Приглашение закрыто. Личные ссылки участников продолжают работать.';
  });
}
function teamJoin_(value) {
  const fields = ['protocol', 'action', 'invite', 'nick', 'website'];
  if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).some(k => !fields.includes(k)) ||
      value.protocol !== TeamCore.protocol || value.action !== 'join' || typeof value.invite !== 'string' ||
      !/^[a-f0-9]{64}$/.test(value.invite) || value.website !== '') TeamCore.fail('invalid_invitation');
  const nick = teamJoinNick_(value.nick);
  return teamLocked_(function () {
    // Тот же lock, что у выдачи ссылок, закрытия приглашения, одобрения и записи отметок.
    const config = teamConfig_(), p = teamProps_();
    const invitationHash = p.getProperty('TEAM_JOIN_HASH');
    if (invitationHash !== teamHash_(value.invite, config.salt + ':join')) TeamCore.fail('invalid_invitation');
    let admissions;
    try { admissions = JSON.parse(p.getProperty('TEAM_JOIN_ADMISSIONS') || 'null'); }
    catch (_) { TeamCore.fail('storage_unavailable'); }
    if (!admissions || admissions.version !== 1 || admissions.hash !== invitationHash ||
        !Number.isSafeInteger(admissions.count) || admissions.count < 0 || admissions.count > 30) TeamCore.fail('storage_unavailable');
    if (admissions.count >= 30) TeamCore.fail('join_invitation_limit');
    const approvalSetting = p.getProperty('TEAM_JOIN_APPROVAL');
    // Без настройки участник активен сразу; явное «да» оставляет прежний режим ожидания.
    const approval = approvalSetting !== null && approvalSetting !== '' && approvalSetting !== 'нет';
    const book = teamBook_(config), people = teamPeople_(book);
    teamJoinUnique_(people, nick);
    if (approval && people.filter(person => person.status === 'ожидает').length >= 15) TeamCore.fail('join_pending_limit');
    const now = Date.now();
    let ledger;
    try { ledger = JSON.parse(p.getProperty('TEAM_JOIN_RATE') || '{"version":1,"times":[]}'); }
    catch (_) { TeamCore.fail('storage_unavailable'); }
    if (!ledger || ledger.version !== 1 || !Array.isArray(ledger.times) || ledger.times.length > 30 ||
        ledger.times.some(at => !Number.isSafeInteger(at) || at < 0 || at > now)) TeamCore.fail('storage_unavailable');
    const recent = ledger.times.filter(at => now - at < 3600000);
    if (recent.length >= 30) TeamCore.fail('join_rate_limit');
    const id = Math.max(Number(p.getProperty('TEAM_NEXT_PARTICIPANT_ID')) || 1, ...people.filter(person => TeamCore.id(person.id)).map(person => person.id + 1));
    if (!TeamCore.id(id) || !TeamCore.id(id + 1)) TeamCore.fail('storage_unavailable');
    const key = teamJoinSecret_(), status = approval ? 'ожидает' : 'да';
    // Резерв до записи: обрыв не позволяет обойти лимит или повторно выдать номер.
    p.setProperties({ TEAM_JOIN_RATE: JSON.stringify({ version: 1, times: [...recent, now] }),
      TEAM_JOIN_ADMISSIONS: JSON.stringify({ ...admissions, count: admissions.count + 1 }), TEAM_NEXT_PARTICIPANT_ID: String(id + 1) });
    const sheet = teamSheet_(book, 'people'), row = sheet.getLastRow() + 1;
    teamEnsureRows_(sheet, row);
    teamInvalidate_();
    sheet.getRange(row, 1, 1, 6).setValues([[id, nick, teamHash_(key, config.salt), status, new Date(now), new Date(now)]]);
    SpreadsheetApp.flush();
    teamInvalidate_();
    // Единственный ответ с исходным личным ключом. Ни приглашения, ни хешей в нём нет.
    return { protocol: TeamCore.protocol, ok: true, joined: { key }, me: { id, nick, status: approval ? 'pending' : 'active' }, mode: config.mode };
  });
}
function approveSelectedTeamParticipants() {
  return teamLocked_(function () {
    const book = teamJoinOwnerBook_(), range = book.getActiveRange();
    if (!range || range.getSheet().getName() !== 'Участники' || range.getRow() < 2 || range.getRow() + range.getNumRows() - 1 > range.getSheet().getLastRow()) throw Error('Выберите строки участников без заголовка.');
    const people = teamPeople_(book), selected = people.filter(p => p.row >= range.getRow() && p.row < range.getRow() + range.getNumRows());
    if (selected.length !== range.getNumRows() || selected.some(p => !TeamCore.id(p.id) || !p.nick || !p.keyHash || !['ожидает', 'да'].includes(p.status))) throw Error('Выберите только ожидающих или уже одобренных участников. Для отключённых используйте «Включить доступ участнику».');
    teamInvalidate_();
    range.getSheet().getRange(range.getRow(), 4, range.getNumRows(), 1).setValues(selected.map(() => ['да']));
    SpreadsheetApp.flush();teamInvalidate_();return 'Выбранные участники одобрены.';
  });
}
// До формы сайта: владелец проверяет именно опубликованное /exec, не сохраняет секрет в свойства.
function runTeamJoinAcceptance() {
  const ui = SpreadsheetApp.getUi();
  teamJoinOwnerBook_();
  const answer = ui.prompt('Проверка вступления', 'Вставьте приглашение из окна выдачи. Оно используется только в памяти; не вставляйте его в код или свойства.', ui.ButtonSet.OK_CANCEL);
  if (answer.getSelectedButton() !== ui.Button.OK) return;
  const match = answer.getResponseText().trim().match(/#join=([a-f0-9]{64})$/);
  if (!match) throw Error('Нужна ссылка-приглашение из меню таблицы.');
  const endpoint = teamProps_().getProperty('TEAM_WEB_APP_URL');
  if (!/^https:\/\/script\.google\.com\/macros\/s\/[\w-]+\/exec$/.test(endpoint || '')) throw Error('Укажите TEAM_WEB_APP_URL: адрес действующего развёртывания /exec.');
  const site = teamJoinSite_(), nick = 'Тест вступления ' + Utilities.getUuid().slice(0, 8);
  let data;
  try {
    const response = UrlFetchApp.fetch(endpoint, { method: 'post', contentType: 'text/plain;charset=UTF-8',
      payload: JSON.stringify({ protocol: TeamCore.protocol, action: 'join', invite: match[1], nick, website: '' }), muteHttpExceptions: true, followRedirects: true });
    if (response.getResponseCode() !== 200) throw Error('http');
    data = JSON.parse(response.getContentText());
  } catch (_) { throw Error('Нет подтверждения вступления. Проверьте лист «Участники» перед повтором; для существующей строки перевыпустите ссылку.'); }
  if (!data || data.protocol !== TeamCore.protocol || !data.ok || !data.joined || !/^[a-f0-9]{64}$/.test(data.joined.key || '') || data.me?.nick !== nick) {
    throw Error('Вступление не подтверждено. Проверьте версию развёртывания, приглашение и лимиты.');
  }
  // Адрес сайта проверен, ключ ограничен hex: HTML не содержит произвольного ввода.
  const link = site + '#key=' + data.joined.key;
  const safeLink = link.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
  ui.showModalDialog(HtmlService.createHtmlOutput('<p>Появился участник «' + nick + '». Проверьте его статус на листе «Участники».</p>' +
    '<p>Личная ссылка тестового участника — сохраните сейчас, не пересылайте другим:</p><textarea readonly style="width:100%;height:100px">' + safeLink + '</textarea>')
    .setWidth(560).setHeight(280), 'Проверка вступления через опубликованный скрипт');
}
function setupTeamJoinNotifications() {
  teamJoinOwnerBook_();
  for (const trigger of ScriptApp.getProjectTriggers()) if (trigger.getHandlerFunction() === 'notifyTeamJoinOwner') ScriptApp.deleteTrigger(trigger);
  if (teamProps_().getProperty('TEAM_JOIN_NOTIFY') !== 'да') return 'Уведомления выключены.';
  ScriptApp.newTrigger('notifyTeamJoinOwner').timeBased().atHour(10).everyDays(1).inTimezone('Europe/Moscow').create();
  return 'Проверка новых ожидающих включена раз в сутки, между 10:00 и 11:00 МСК.';
}
function notifyTeamJoinOwner() {
  return teamLocked_(function () {
    const p = teamProps_();
    if (p.getProperty('TEAM_JOIN_NOTIFY') !== 'да') return 'Уведомления выключены.';
    const config = teamConfig_(), book = teamBook_(config);
    // Владелец самой таблицы, совпадающий с аккаунтом таймера. Редактор не становится адресатом.
    const recipient = teamJoinOwnerEmail_(book);
    const day = Utilities.formatDate(new Date(), 'Europe/Moscow', 'yyyy-MM-dd');
    let last;
    try { last = JSON.parse(p.getProperty('TEAM_JOIN_NOTICE') || '{"cursor":0}'); }
    catch (_) { throw Error('Повреждена отметка уведомления. Проверьте настройки.'); }
    if (!last || !Number.isSafeInteger(last.cursor) || last.cursor < 0) throw Error('Повреждена отметка уведомления. Проверьте настройки.');
    if (last.day === day) return 'Сегодня проверка письма уже выполнена.';
    const pending = teamPeople_(book).filter(person => person.status === 'ожидает' && person.id > last.cursor);
    if (!pending.length) return 'Новых ожидающих нет.';
    if (MailApp.getRemainingDailyQuota() < 1) throw Error('Исчерпана квота писем Google. Новые ожидающие сохранены в таблице.');
    // Резерв дня до отправки: даже неопределённый исход доставки не создаёт повторных писем.
    const notice = { day, cursor: last.cursor, sendingThrough: Math.max(...pending.map(person => person.id)), state: 'reserved' };
    p.setProperty('TEAM_JOIN_NOTICE', JSON.stringify(notice));
    try {
      MailApp.sendEmail({ to: recipient, subject: 'Power of Running: новые участники ожидают одобрения',
        body: 'Новых ожидающих: ' + pending.length + '\n' + pending.map(person => person.nick).join('\n') +
          '\n\nОткройте лист «Участники»: https://docs.google.com/spreadsheets/d/' + config.bookId + '/edit' });
    } catch (_) { throw Error('Письмо не подтверждено. Проверьте лист «Участники»; сегодня повторной отправки не будет.'); }
    p.setProperty('TEAM_JOIN_NOTICE', JSON.stringify({ day, cursor: notice.sendingThrough, state: 'sent' }));
    return 'Уведомление владельцу отправлено.';
  });
}
