const { test } = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const { harness } = require('./team-harness.cjs');

function setup(mode = 'sheet') {
  const h = harness();
  h.props.TEAM_JOIN_APPROVAL = 'да'; // Отдельные проверки ожидания; рабочее значение по умолчанию — доступ сразу.
  const old = h.add(1, 'Прежний участник');
  if (mode === 'fast') h.ctx.enableTeamFastStore();
  h.state.ui = true;
  h.ctx.createTeamInvitation();
  const invite = h.state.dialog.match(/#join=([a-f0-9]{64})/)[1];
  const join = (nick = 'Новый участник', extra = {}) => h.post({ protocol: 'team-marks-v1', action: 'join', invite, nick, website: '', ...extra });
  return { h, old, invite, join };
}
function keyFromDialog(h) { return h.state.dialog.match(/#key=([a-f0-9]{64})/)[1]; }

for (const mode of ['sheet', 'fast']) {
  test(`${mode}: вступление хранит только хеш и выдаёт ключ ровно в ответе создания`, () => {
    const { h, old, invite, join } = setup(mode);
    const result = join('  Ёлка  '), key = result.joined.key;
    assert.equal(result.ok, true); assert.match(key, /^[a-f0-9]{64}$/);
    assert.deepEqual(result.me, { id: 2, nick: 'Ёлка', status: 'pending' });
    const row = h.sheets.get('Участники').cells[2];
    assert.equal(row[1], 'Ёлка'); assert.equal(row[3], 'ожидает');
    assert.equal(row[2], h.ctx.teamHash_(key, h.props.TEAM_SALT));
    const durable = JSON.stringify([...h.sheets.values()].map(s => s.cells)) + JSON.stringify(h.props) + JSON.stringify(h.state.logs);
    assert.ok(!durable.includes(key)); assert.ok(!durable.includes(invite));
    assert.equal(h.read(old).ok, true);
    const subsequent = JSON.stringify(h.read(key));
    for (const secret of [key, invite, row[2], h.props.TEAM_JOIN_HASH]) assert.ok(!subsequent.includes(secret));
    assert.equal(join('елка').error, 'nick_taken');
  });
  test(`${mode}: ожидающий видит только количества и себя, не пишет отметки или заявки`, () => {
    const { h, old, join } = setup(mode);
    h.post(h.make(old));
    const key = join().joined.key;
    const read = h.read(key);
    assert.equal(read.me.status, 'pending'); assert.deepEqual(read.own, []);
    assert.equal(read.races[900001].want.count, 1);
    assert.ok(!JSON.stringify(read).includes('Прежний участник'));
    assert.ok(!JSON.stringify(read.races).includes('members'));
    const before = JSON.stringify([...h.sheets.values()].map(s => s.cells));
    const properties = JSON.stringify(h.props);
    assert.equal(h.post(h.make(key)).error, 'pending');
    assert.equal(h.post(h.make(key, { kind: 'купил', distanceId: 11 })).error, 'pending');
    assert.equal(h.post({ protocol:'team-marks-v1',action:'proposal',key,requestId:crypto.randomUUID(),
      data:{name:'Старт',place:'Город',date:'2027',source:'https://example.org/',type:'Трейл'} }).error, 'pending');
    assert.equal(JSON.stringify([...h.sheets.values()].map(s => s.cells)), before);
    assert.equal(JSON.stringify(h.props), properties);
    assert.ok(!JSON.stringify(h.read()).includes('Новый участник'));
  });
  test(`${mode}: одобрение нескольких строк сразу снимает ограничение, отключение возвращает запрет`, () => {
    const { h, join } = setup(mode);
    const a = join('Первый').joined.key, b = join('Второй').joined.key;
    h.read(a); // Тёплый кэш до одобрения.
    h.state.selection = h.sheets.get('Участники').getRange(3, 2, 2, 1);
    h.ctx.approveSelectedTeamParticipants();
    for (const key of [a, b]) {
      assert.notEqual(h.read(key).me.status, 'pending');
      assert.equal(h.post(h.make(key)).ok, true);
    }
    assert.equal(h.read(a).races[900001].want.members.length, 2);
    h.state.selection = h.sheets.get('Участники').getRange(3, 2);
    h.ctx.disableTeamParticipant();
    assert.equal(h.read(a).error, 'inactive'); assert.equal(h.post(h.make(a)).error, 'inactive');
  });
  test(`${mode}: ручное «да»/«нет» действует после сброса или истечения 60 секунд кэша`, () => {
    const { h, join } = setup(mode), key = join().joined.key;
    h.read(key);
    const s = h.sheets.get('Участники'); s.getRange(3,4).setValue('да');
    h.ctx.onEdit({range:s.getRange(3,4)});
    assert.equal(h.post(h.make(key)).ok, true);
    s.getRange(3,4).setValue('нет'); h.state.now += 60000;
    assert.equal(h.read(key).error, 'inactive');
  });
  test(`${mode}: перевыпуск ожидающему сохраняет статус, старые личные ссылки работают`, () => {
    const { h, old, join } = setup(mode), key = join().joined.key;
    h.state.selection = h.sheets.get('Участники').getRange(3, 2);
    h.ctx.issueTeamLink(); const replacement = keyFromDialog(h);
    assert.equal(h.read(key).error, 'invalid_key'); assert.equal(h.read(replacement).me.status, 'pending');
    assert.equal(h.post(h.make(replacement)).error, 'pending');
    h.ctx.closeTeamInvitation(); assert.equal(h.read(old).ok, true);
    assert.equal(h.post(h.make(old)).ok, true);
  });
}
test('код приглашения заменяется и закрывается без изменения личных ключей', () => {
  const { h, old, invite, join } = setup();
  h.ctx.createTeamInvitation();
  assert.equal(join().error, 'invalid_invitation');
  const next = h.state.dialog.match(/#join=([a-f0-9]{64})/)[1];
  assert.notEqual(next, invite);
  assert.equal(join('Первый', { invite: next }).ok, true);
  h.ctx.closeTeamInvitation(); assert.equal(join('Второй', { invite: next }).error, 'invalid_invitation');
  assert.equal(h.read(old).ok, true);
});
test('уникальность ника распространяется на старых, отключённых, ожидающих и незавершённые строки', () => {
  const { h, join } = setup();
  h.add(3, 'Семён', 'нет');
  assert.equal(join('  СЕМЕН  ').error, 'nick_taken');
  assert.equal(join('ПРЕЖНИЙ УЧАСТНИК').error, 'nick_taken');
  h.sheets.get('Участники').getRange(4,2).setValue('Зарезервирован');
  assert.equal(join('зарезервирован').error, 'nick_taken');
  assert.equal(join('Е\u0308ж').ok, true); assert.equal(join('еж').error, 'nick_taken');
  h.state.selection = h.sheets.get('Участники').getRange(4,2);
  h.sheets.get('Участники').getRange(4,2).setValue('СЕМЕН');
  assert.throws(() => h.ctx.issueTeamLink(), error => error.code === 'nick_taken');
});
test('валидация ника и ловушки не создаёт строк и не раскрывает секреты', () => {
  const { h, invite, join } = setup();
  for (const nick of ['', ' ', 'a'.repeat(41), 'Ник\n', '=IMPORTXML("x")', "'Ник", 'Ник\u202e', null, {}, ['Ник']]) assert.equal(join(nick).error, 'invalid_nick');
  assert.equal(join('a'.repeat(40)).ok, true);
  for (const extra of [{ website:'bot' }, { website:undefined }, { participantId:1 }, { active:'да' }, { invite:'x' }, { protocol:'bad' }]) {
    const result = join('Свободный', extra);
    assert.equal(result.ok, false); assert.ok(!JSON.stringify(result).includes(invite));
  }
  assert.equal(h.sheets.get('Участники').getLastRow(), 3);
});
test('15 ожидающих на команду; одобрение/отклонение освобождает место', () => {
  const { h, join } = setup();
  for (let n=0;n<15;n++) assert.equal(join('Ник '+n).ok, true);
  assert.equal(join('Лишний').error, 'join_pending_limit');
  h.sheets.get('Участники').getRange(3,4).setValue('нет');
  assert.equal(join('Новый').ok, true);
});
test('30 вступлений в скользящий час, без сброса при новом приглашении и при потере кэша', () => {
  const { h, join } = setup(); h.props.TEAM_JOIN_APPROVAL = 'нет';
  for (let n=0;n<30;n++) assert.equal(join('Ник '+n).me.status, 'active');
  h.cache.clear(); h.ctx.createTeamInvitation();
  const invite = h.state.dialog.match(/#join=([a-f0-9]{64})/)[1];
  h.state.now += 3599999;
  assert.equal(join('Лишний', {invite}).error, 'join_rate_limit');
  h.state.now += 1;
  assert.equal(join('Следующий', {invite}).ok, true);
});
test('без настройки участник сразу активен в обоих режимах; явное одобрение остаётся по желанию', () => {
  for (const mode of ['sheet', 'fast']) for (const setting of [undefined, '', 'нет', 'да', 'NO', 'false']) {
    const { h, join } = setup(mode);
    if (setting === undefined) delete h.props.TEAM_JOIN_APPROVAL; else h.props.TEAM_JOIN_APPROVAL = setting;
    const result = join(), automatic = setting === undefined || setting === '' || setting === 'нет';
    assert.equal(result.me.status, automatic ? 'active' : 'pending');
    assert.equal(h.post(h.make(result.joined.key)).ok, automatic);
  }
});
test('автоматический доступ не включает отключённые аккаунты и не обходит запрет повторного ника', () => {
  const { h, join }=setup();delete h.props.TEAM_JOIN_APPROVAL;
  const key=join('Участник').joined.key;
  h.state.selection=h.sheets.get('Участники').getRange(3,2);h.ctx.disableTeamParticipant();
  assert.equal(h.read(key).error,'inactive');assert.equal(h.post(h.make(key)).error,'inactive');
  assert.equal(join('УЧАСТНИК').error,'nick_taken');assert.equal(h.sheets.get('Участники').cells[2][3],'нет');
});
test('старые ожидающие не блокируют новый автоматический доступ и не одобряются задним числом', () => {
  const { h, join }=setup();for(let n=0;n<15;n++)join('Ожидающий '+n);
  delete h.props.TEAM_JOIN_APPROVAL;assert.equal(join('Сразу активный').me.status,'active');
  assert.equal(h.sheets.get('Участники').cells[2][3],'ожидает');
});
test('ошибки и занятая блокировка не открывают исходный запрос, ключи, приглашение или хеши', () => {
  const { h, invite, join } = setup();
  h.state.busy = true; assert.equal(join().error, 'busy');h.state.busy = false;
  h.state.fail = range => range.sheet.name === 'Участники';
  const error = join();assert.equal(error.error, 'storage_unavailable');
  const serialized = JSON.stringify(error) + JSON.stringify(h.state.logs);
  for (const secret of [invite, h.props.TEAM_JOIN_HASH, 'internal-id-secret']) assert.ok(!serialized.includes(secret));
  assert.equal(join().ok, true);assert.equal(h.sheets.get('Участники').cells[2][0], 3);
});
test('обрыв ответа после записи не создаёт дубль, владелец восстанавливает ссылку', () => {
  const { h, join } = setup();h.state.failFlush = () => true;
  assert.equal(join().error, 'storage_unavailable');
  assert.equal(join().error, 'nick_taken');
  assert.equal(h.sheets.get('Участники').getLastRow(), 3);
  h.state.selection = h.sheets.get('Участники').getRange(3,2);h.ctx.issueTeamLink();
  assert.equal(h.read(keyFromDialog(h)).me.status, 'pending');
});
test('приглашение требует UI до замены хеша, и операции владельца требуют рабочую таблицу', () => {
  const { h, join } = setup();h.state.ui=false;
  assert.throws(() => h.ctx.createTeamInvitation(), /getUi/);assert.equal(join().ok, true);
  h.ctx.SpreadsheetApp.getActiveSpreadsheet = () => null;
  assert.throws(() => h.ctx.closeTeamInvitation(), /таблицу/);
  assert.throws(() => h.ctx.approveSelectedTeamParticipants(), /таблицу/);
});
test('массовое одобрение не включает отключённых и не изменяет неполный выбор', () => {
  const { h, join } = setup();join();h.add(3,'Отключён','нет');
  const s=h.sheets.get('Участники');h.state.selection=s.getRange(3,1,2,1);
  assert.throws(() => h.ctx.approveSelectedTeamParticipants(), /отключённых/);assert.equal(s.cells[2][3],'ожидает');
  for(const range of [s.getRange(1,1),s.getRange(3,1,10,1),h.sheets.get('Отметки').getRange(2,1)]) {
    h.state.selection=range;assert.throws(() => h.ctx.approveSelectedTeamParticipants());
  }
});
test('уведомления по умолчанию выключены; таймер включается отдельно и повторяемо', () => {
  const { h, join } = setup();join();h.ctx.notifyTeamJoinOwner();assert.equal(h.state.emails,undefined);
  h.props.TEAM_JOIN_NOTIFY='да';h.ctx.setupTeamJoinNotifications();h.ctx.setupTeamJoinNotifications();
  const triggers=h.triggers.filter(t=>t.getHandlerFunction()==='notifyTeamJoinOwner');
  assert.equal(triggers.length,1);assert.equal(triggers[0].days,1);assert.equal(triggers[0].timezone,'Europe/Moscow');
  h.props.TEAM_JOIN_NOTIFY='нет';h.ctx.setupTeamJoinNotifications();assert.equal(h.triggers.length,0);
});
test('письмо только владельцу раз в московские сутки, только о новых ожидающих, без секретов', () => {
  const { h, invite, join } = setup();h.props.TEAM_JOIN_NOTIFY='да';
  const key=join('Первый').joined.key;h.ctx.notifyTeamJoinOwner();
  assert.equal(h.state.emails.length,1);const mail=h.state.emails[0];
  assert.equal(mail.to,'owner@example.invalid');assert.ok(mail.body.includes('Первый'));assert.ok(mail.body.includes('Новых ожидающих: 1'));
  for(const secret of [key,invite,h.props.TEAM_JOIN_HASH,h.sheets.get('Участники').cells[2][2]]) assert.ok(!JSON.stringify(mail).includes(secret));
  join('Второй');h.ctx.notifyTeamJoinOwner();assert.equal(h.state.emails.length,1);
  h.state.now += 86400000;h.ctx.notifyTeamJoinOwner();assert.equal(h.state.emails.length,2);
  assert.ok(h.state.emails[1].body.includes('Второй'));assert.ok(!h.state.emails[1].body.includes('Первый'));
  h.state.now += 86400000;h.ctx.notifyTeamJoinOwner();assert.equal(h.state.emails.length,2);
});
test('неизвестная доставка не вызывает второго письма в тот же день, на следующий повторяется', () => {
  const { h, join } = setup();h.props.TEAM_JOIN_NOTIFY='да';join();h.state.failMail=true;
  assert.throws(()=>h.ctx.notifyTeamJoinOwner(),/сегодня повторной/);
  h.state.failMail=false;h.ctx.notifyTeamJoinOwner();assert.equal(h.state.emails.length,0);
  h.state.now+=86400000;h.ctx.notifyTeamJoinOwner();assert.equal(h.state.emails.length,1);
});
test('нет адреса, квоты или новых ожидающих — письмо не уходит', () => {
  const { h, join } = setup();h.props.TEAM_JOIN_NOTIFY='да';h.ctx.notifyTeamJoinOwner();assert.equal(h.state.emails,undefined);
  join();h.ctx.Session.getEffectiveUser=()=>({getEmail:()=>''});assert.throws(()=>h.ctx.notifyTeamJoinOwner(),/владельца/);
  h.ctx.Session.getEffectiveUser=()=>({getEmail:()=> 'owner@example.invalid'});
  h.ctx.MailApp.getRemainingDailyQuota=()=>0;assert.throws(()=>h.ctx.notifyTeamJoinOwner(),/квота/);
  assert.equal(h.props.TEAM_JOIN_NOTICE,undefined);
});
test('проверка владельца использует опубликованный POST и показывает личную ссылку только в диалоге', () => {
  const { h, invite } = setup();
  const getUi=h.ctx.SpreadsheetApp.getUi;
  h.ctx.SpreadsheetApp.getUi=()=>({...getUi(),ButtonSet:{OK_CANCEL:'buttons'},Button:{OK:'ok'},
    prompt:()=>({getSelectedButton:()=> 'ok',getResponseText:()=> 'https://example.org/#join='+invite})});
  const result=h.ctx.runTeamJoinAcceptance();assert.equal(result,undefined);
  assert.equal(h.sheets.get('Участники').cells[2][3],'ожидает');
  const key=keyFromDialog(h);assert.equal(h.read(key).me.status,'pending');
  assert.ok(!JSON.stringify(h.props).includes(key));assert.deepEqual(h.state.logs,[]);
  assert.equal(h.state.fetches.length,1);assert.equal(h.state.fetches[0].options.method,'post');
});
test('полночь для писем наступает по Москве, а не по часовому поясу проекта', () => {
  const { h, join }=setup();h.props.TEAM_JOIN_NOTIFY='да';
  h.state.now=Date.parse('2026-12-09T20:59:00Z');join('Первый');h.ctx.notifyTeamJoinOwner();
  join('Второй');h.state.now+=60000;h.ctx.notifyTeamJoinOwner();assert.equal(h.state.emails.length,2);
});
test('повреждённый или будущий журнал лимитов закрывает вступление, не сбрасывает защиту', () => {
  const { h, join }=setup();
  for(const value of ['bad','null','{}',JSON.stringify({version:1,times:[h.state.now+1]})]) {
    h.props.TEAM_JOIN_RATE=value;assert.equal(join().error,'storage_unavailable');
  }
  assert.equal(h.sheets.get('Участники').getLastRow(),2);
});
test('другой редактор не получает письмо и не меняет приглашение или одобрение от имени владельца', () => {
  const { h, join }=setup();join();h.props.TEAM_JOIN_NOTIFY='да';
  const hash=h.props.TEAM_JOIN_HASH;
  h.ctx.Session.getEffectiveUser=()=>({getEmail:()=> 'editor@example.invalid'});
  for(const run of [h.ctx.createTeamInvitation,h.ctx.closeTeamInvitation,h.ctx.approveSelectedTeamParticipants,
    h.ctx.setupTeamJoinNotifications,h.ctx.notifyTeamJoinOwner]) assert.throws(()=>run(),/владельца/);
  assert.equal(h.props.TEAM_JOIN_HASH,hash);assert.equal(h.state.emails,undefined);
  h.book.getOwner=()=>null;assert.throws(()=>h.ctx.notifyTeamJoinOwner(),/владельца/);
});
test('приглашение не является личным ключом, а личный ключ не является приглашением', () => {
  const { h, old, invite, join }=setup();
  assert.equal(h.read(invite).error,'invalid_key');
  assert.equal(join('Ник',{invite:old}).error,'invalid_invitation');
  assert.equal(join('Ник',{invite:h.props.TEAM_JOIN_HASH}).error,'invalid_invitation');
});
test('второе вступление во время записи первой строки не обходит общую блокировку', () => {
  const { h, join }=setup();let nested;
  h.state.fail=range=>{
    if(range.sheet.name==='Участники') {
      assert.equal(h.state.locked,true);h.state.fail=null;nested=join('Одновременно');
    }
    return false;
  };
  assert.equal(join('Одновременно').ok,true);assert.equal(nested.error,'busy');
  assert.equal(join('Одновременно').error,'nick_taken');assert.equal(h.sheets.get('Участники').getLastRow(),3);
});
test('одно приглашение допускает только 30 вступлений за всё время, включая отключённых участников', () => {
  const { h, join }=setup();delete h.props.TEAM_JOIN_APPROVAL;
  for(let n=0;n<30;n++) {
    if(n===20)h.state.now+=3600000;
    assert.equal(join('Участник '+n).me.status,'active');
  }
  h.state.now+=3600000;h.cache.clear();
  h.sheets.get('Участники').getRange(3,4).setValue('нет');
  assert.equal(join('Лишний').error,'join_invitation_limit');
  h.ctx.createTeamInvitation();const invite=h.state.dialog.match(/#join=([a-f0-9]{64})/)[1];
  assert.equal(join('Следующий',{invite}).ok,true);
  assert.equal(JSON.parse(h.props.TEAM_JOIN_ADMISSIONS).count,1);
});
test('сбой записи резервирует место приглашения, повтор с занятым ником место не расходует', () => {
  const { h, join }=setup();h.state.fail=range=>range.sheet.name==='Участники';
  assert.equal(join().error,'storage_unavailable');assert.equal(JSON.parse(h.props.TEAM_JOIN_ADMISSIONS).count,1);
  assert.equal(join().ok,true);assert.equal(JSON.parse(h.props.TEAM_JOIN_ADMISSIONS).count,2);
  assert.equal(join().error,'nick_taken');assert.equal(JSON.parse(h.props.TEAM_JOIN_ADMISSIONS).count,2);
});
test('повреждение или удаление счётчика приглашения не снимает предел вступлений', () => {
  const { h, join }=setup();
  for(const value of [undefined,'bad','null',JSON.stringify({version:1,hash:h.props.TEAM_JOIN_HASH,count:-1}),
    JSON.stringify({version:1,hash:'wrong',count:0})]) {
    if(value===undefined)delete h.props.TEAM_JOIN_ADMISSIONS;else h.props.TEAM_JOIN_ADMISSIONS=value;
    assert.equal(join().error,'storage_unavailable');
  }
  assert.equal(h.sheets.get('Участники').getLastRow(),2);
});

test('25 человек вступают подряд без ожидания, повторный вход не расходует лимиты', () => {
  const { h, join }=setup();delete h.props.TEAM_JOIN_APPROVAL;
  const keys=[];for(let n=0;n<25;n++)keys.push(join('Участник '+n).joined.key);
  for(const key of keys){assert.equal(h.read(key).ok,true);assert.equal(h.post(h.make(key)).ok,true);}
  assert.equal(JSON.parse(h.props.TEAM_JOIN_RATE).times.length,25);
  assert.equal(JSON.parse(h.props.TEAM_JOIN_ADMISSIONS).count,25);
  assert.equal(h.sheets.get('Участники').cells.slice(2).every(row=>row[3]==='да'),true);
});
