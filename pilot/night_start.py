"""Ночное время детского старта не публикуется без вопроса (23.12.2026).

В карточках площадки время бывает заполнено заглушкой: HARD RUN — детская миля в 06:00 и 25 км
в 01:00, «Южный слон» — детский трейл в 05:00. Детских стартов ночью не бывает, поэтому такое
время в календарь само не попадает: ни у нового старта, ни при обновлении. Взрослый ночной старт
сам по себе обычен (ультратрейлы, «Дорога в Лавру»); сомнительным он считается только в один день
с ночным детским стартом того же события — часы такой карточки неверны целиком.

Время, сверенное человеком по положению (`regulations` реестра), не трогается.
"""
EVENING, MORNING = 22, 7
HELD = 'heldTime'  # прочитанное, но не опубликованное время дистанции
KIDS_REASON = 'Детский старт между 22:00 и 07:00 по местному времени: похоже на ошибку в карточке, нужна сверка'
ADULT_REASON = 'Ночной старт в один день с ночным детским стартом того же события: часы в карточке неверны, нужна сверка'


def night(clock):
    """'ЧЧ:ММ' в ночные часы; пустое значение — нет."""
    return bool(clock) and not MORNING <= int(clock[:2]) < EVENING


def verified(race_id, slot_id, value):
    """Значение «ГГГГ-ММ-ДД ЧЧ:ММ» записано в положении, сверенном человеком."""
    from pilot.check_sources import reviewed_regulations
    return any(f['field'] == 'slot_start' and f.get('slot_id') == slot_id and f['value'] == value
               for f in reviewed_regulations().get(str(race_id), {}).get('facts', []))


def doubtful_kids_days(race_id, slots, first_day):
    """Дни, в которые у события есть несверенный ночной детский старт: опубликованный или задержанный."""
    days = set()
    for slot in slots:
        clock = slot.get('time') or slot.get(HELD)
        day = slot.get('date', first_day)
        if slot.get('audience') == 'kids' and night(clock) and not verified(race_id, slot.get('id'), f'{day} {clock}'):
            days.add(day)
    return days


def reason(race_id, slot, value, kids_days):
    """Почему новое значение «ГГГГ-ММ-ДД ЧЧ:ММ» нельзя публиковать без вопроса, или None."""
    day, clock = value[:10], value[11:]
    if not night(clock) or verified(race_id, slot.get('id'), value):
        return None
    if slot.get('audience') == 'kids':
        return KIDS_REASON
    return ADULT_REASON if day in kids_days else None


def hold_new(slots, first_day):
    """Снимает сомнительное время у дистанций нового старта, оставляя его для вопроса в очереди."""
    days = doubtful_kids_days(None, slots, first_day)
    for slot in slots:
        day = slot.get('date', first_day)
        if night(slot.get('time')) and (slot.get('audience') == 'kids' or day in days):
            slot[HELD] = slot.pop('time')


def questions(baselines, checked_at):
    """Вопросы очереди по задержанному времени и уже опубликованным ночным детским стартам."""
    for name, race in baselines.items():
        for slot in race.get('slots', ()):
            day = slot.get('date', race['dates'][0])
            if slot.get('time'):
                clock, state = slot['time'], 'опубликовано'
                why = slot.get('audience') == 'kids' and reason(race['id'], slot, f'{day} {clock}', set())
            else:
                clock, state = slot.get(HELD), 'не опубликовано'
                why = clock and (KIDS_REASON if slot.get('audience') == 'kids' else ADULT_REASON)
            if not why:
                continue
            url = (slot.get('sourceBinding') or {}).get('url') or next((u for u in race.get('links', ()) if u), '')
            key = f"{race['id']}:night_start:course-{slot['id']}"
            yield key, {'category': 'change', 'race_id': race['id'], 'race': name, 'field': 'night_start',
                        'start': race['dates'][0], 'subject': slot.get('label') or slot.get('name') or f"{slot['km']} км",
                        'current': None,
                        'observations': [dict(source='calendar', url=url, value=f'{day} {clock}', rank=1,
                                              evidence=f'{why} ({state})', decision='review', slot_id=slot['id'],
                                              slot_km=slot['km'], checked_at=checked_at)]}
