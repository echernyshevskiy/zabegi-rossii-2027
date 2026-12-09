// Чистая логика: без Google, сети, часов и случайных значений.
var TeamCore = (function () {
  'use strict';
  const protocol = 'team-marks-v1';
  const messages = {
    invalid_contact: 'Проверьте тему, текст и ссылку обращения. Личную ссылку участника не прикладывайте.',
    contact_expired: 'Время отправки истекло. Нажмите «Отправить обращение» ещё раз.',
    contacts_not_configured: 'Форма обращений пока недоступна. Можно написать владельцу в Telegram.',
    contact_limit: 'Лимит обращений достигнут. Попробуйте через час или напишите владельцу в Telegram.',
    mark_limit: 'Достигнут предел 150 отметок. Снимите ненужную отметку и повторите сохранение.',
    fast_backlog: 'Журнал ожидает переноса в таблицу. Подождите минуту и нажмите «Повторить».',
    fast_full: 'Быстрое хранилище заполнено. Сообщите владельцу: доступен возврат в режим таблицы.',
    fast_rollback_required: 'Возврат в режим таблицы не завершён. Сообщите владельцу календаря.',
    invalid_proposal: 'Проверьте поля заявки: название, место, дату в 2027 году и ссылку на источник.',
    proposals_not_configured: 'Приём заявок ещё не настроен. Сообщите владельцу календаря.',
    proposal_limit: 'Можно отправить не больше 10 заявок за час. Повторите позже.',
    invalid_nick: 'Введите ник от 1 до 40 знаков без служебных символов и знака формулы в начале.',
    nick_taken: 'Этот ник уже занят. Если это вы и вы потеряли ссылку — напишите владельцу в Telegram',
    invalid_invitation: 'Приглашение недействительно или закрыто. Напишите владельцу в Telegram.',
    join_pending_limit: 'Слишком много участников ожидают одобрения. Напишите владельцу в Telegram.',
    join_rate_limit: 'Лимит вступлений за час достигнут. Повторите позже или напишите владельцу в Telegram.',
    join_invitation_limit: 'По этому приглашению достигнут лимит вступлений. Попросите владельца создать новое.',
    pending: 'Отметки станут общими после одобрения владельцем',
    invalid_request: 'Некорректный запрос.', invalid_key: 'Ссылка недействительна. Попросите новую у владельца.',
    inactive: 'Доступ отключён. Обратитесь к владельцу.', invalid_race: 'Такого забега нет в календаре.',
    invalid_distance: 'Такой дистанции нет у забега.', rate_limit: 'Слишком много записей. Подождите минуту.',
    request_expired: 'Запрос устарел. Обновите страницу, проверьте отметку и нажмите её заново.',
    request_clock: 'Проверьте дату и время устройства, затем обновите страницу.',
    request_conflict: 'Номер запроса уже использован для другого действия.',
    busy: 'Хранилище занято. Повторите запрос.', storage_unavailable: 'Общие отметки временно недоступны.',
    not_configured: 'Хранилище ещё не настроено.'
  };
  function fail(code) { const e = new Error(messages[code] || messages.storage_unavailable); e.code = code; throw e; }
  const id = value => Number.isSafeInteger(value) && value > 0;
  function request(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) fail('invalid_request');
    const allowed = ['protocol', 'key', 'requestId', 'raceId', 'kind', 'state', 'distanceId'];
    if (Object.keys(value).some(k => !allowed.includes(k)) || value.protocol !== protocol ||
        typeof value.key !== 'string' || !/^[a-f0-9]{64}$/.test(value.key) ||
        typeof value.requestId !== 'string' || !/^[a-zA-Z0-9-]{16,80}$/.test(value.requestId) ||
        !id(value.raceId) || !['хочу', 'купил'].includes(value.kind) ||
        !['поставить', 'снять'].includes(value.state) ||
        (value.kind === 'купил' ? !id(value.distanceId) : value.distanceId != null)) fail('invalid_request');
    return { requestId: value.requestId, raceId: value.raceId, kind: value.kind,
      state: value.state, distanceId: value.kind === 'купил' ? value.distanceId : null };
  }
  function authenticate(participants, keyHash, allowPending) {
    const matches = participants.filter(p => p.keyHash && p.keyHash === keyHash);
    if (matches.length !== 1 || !id(matches[0].id)) fail('invalid_key');
    if (matches[0].status === 'ожидает') {
      if (allowPending) return matches[0];
      fail('pending');
    }
    if (!matches[0].active) fail('inactive');
    return matches[0];
  }
  function catalog(value) {
    if (!value || value.version !== 1 || !Array.isArray(value.races) || !value.races.length) throw new Error('catalog');
    const seen = new Set();
    for (const race of value.races) {
      if (!id(race.id) || seen.has(race.id) || typeof race.name !== 'string' || !Array.isArray(race.distances)) throw new Error('catalog');
      seen.add(race.id);
      const distances = new Set();
      for (const d of race.distances) {
        if (!id(d.id) || distances.has(d.id) || typeof d.name !== 'string') throw new Error('catalog');
        distances.add(d.id);
      }
    }
    return value;
  }
  function validateRace(r, list) {
    if (!list) return 'по формату';
    const race = list.races.find(item => item.id === r.raceId);
    if (!race) fail('invalid_race');
    if (r.kind === 'купил' && !race.distances.some(d => d.id === r.distanceId)) fail('invalid_distance');
    return 'по каталогу';
  }
  const identity = m => [m.raceId, m.participantId, m.kind, m.distanceId || ''].join(':');
  const fingerprint = r => JSON.stringify([r.raceId, r.kind, r.distanceId, r.state]);
  function apply(marks, entry) {
    const target = identity(entry);
    const rest = marks.filter(m => identity(m) !== target);
    if (entry.state === 'поставить') rest.push({ raceId: entry.raceId, participantId: entry.participantId,
      kind: entry.kind, distanceId: entry.distanceId, updatedAt: entry.at });
    return rest;
  }
  function plan(r, member, marks, journal, list, now) {
    // Повтор выполненного запроса не возвращает старую отметку поверх более новой.
    const previous = journal.find(j => j.participantId === member.id && j.requestId === r.requestId);
    if (previous) {
      if (previous.fingerprint !== fingerprint(r)) fail('request_conflict');
      return { duplicate: true, entry: previous };
    }
    const validation = validateRace(r, list);
    const recent = journal.filter(j => j.participantId === member.id && now - j.at < 60000 && now >= j.at);
    if (recent.length >= 60) fail('rate_limit');
    const mark = { ...r, participantId: member.id };
    const exists = marks.some(m => identity(m) === identity(mark));
    return { duplicate: false, entry: { ...mark, at: now, fingerprint: fingerprint(r),
      status: 'ожидает', validation, changed: exists !== (r.state === 'поставить') } };
  }
  function summary(participants, marks, points, withNames, publicDetails) {
    const people = new Map(participants.filter(p => id(p.id) && p.nick).map(p => [p.id, p.nick]));
    const races = new Map();
    for (const m of marks) {
      if (!people.has(m.participantId)) continue;
      if (!races.has(m.raceId)) races.set(m.raceId, { want: new Set(), run: new Set(), distances: new Map() });
      const race = races.get(m.raceId);
      if (m.kind === 'хочу') race.want.add(m.participantId);
      if (m.kind === 'купил') {
        race.run.add(m.participantId);
        if (!race.distances.has(m.distanceId)) race.distances.set(m.distanceId, new Set());
        race.distances.get(m.distanceId).add(m.participantId);
      }
    }
    const group = ids => {
      const out = { count: ids.size };
      if (withNames) out.members = [...ids].sort((a, b) => a - b).map(id => ({ id, nick: people.get(id) }));
      return out;
    };
    const result = {};
    for (const [id, race] of races) {
      for (const buyer of race.run) race.want.delete(buyer);
      result[id] = { want: group(race.want), run: group(race.run), distances: {} };
      for (const [distance, buyers] of race.distances) result[id].distances[distance] = group(buyers);
    }
    const supportPoints = points.filter(p => p.active && id(p.raceId) && (p.distanceId == null || id(p.distanceId)))
      .map(p => {
        const item = { raceId: p.raceId, distanceId: p.distanceId };
        if (withNames || publicDetails) Object.assign(item, { place: p.place, hours: p.hours, supplies: p.supplies, contact: p.contact });
        return item;
      });
    return { races: result, supportPoints };
  }
  function own(marks, participantId) {
    return marks.filter(m => m.participantId === participantId).map(m => ({
      raceId: m.raceId, kind: m.kind, distanceId: m.distanceId, updatedAt: new Date(m.updatedAt).toISOString()
    }));
  }
  return { protocol, messages, fail, id, request, authenticate, catalog, validateRace, identity, fingerprint, apply, plan, summary, own };
})();
