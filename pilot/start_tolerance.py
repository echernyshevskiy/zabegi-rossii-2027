"""Допуск на расхождение времени старта дистанции — решение владельца от 22.12.2026.

Если источники называют для одной дистанции (однозначная привязка) время одного дня и самое
большое расхождение не больше 30 минут, берётся самое раннее из прочитанных времён, а вопроса
в очередь нет. Больше 30 минут, другой день или неоднозначная привязка — прежние правила.

Порог и сама проверка — только здесь. Очередь решений, автоприменение, свежесть полей,
предварительная проверка и проверка PR вызывают эти функции и не держат своих копий.

Правило действует после служебного времени площадки и записей `service_times`: служебное
время сюда не попадает, и точное расписание из положения или программы общим временем
площадки не заменяется.
"""
from datetime import datetime

TOLERANCE_MINUTES = 30
RULE = 'earliest-within-30-min'


def moment(value):
    """Время старта «ГГГГ-ММ-ДД ЧЧ:ММ» или None; «00:00» — не время, а пустое место площадки."""
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.strptime(value, '%Y-%m-%d %H:%M')
    except ValueError:
        return None
    return None if (stamp.hour, stamp.minute) == (0, 0) else stamp


def spread_minutes(values):
    """Наибольшее расхождение в минутах, если все значения — время одного дня; иначе None."""
    stamps = [moment(value) for value in values]
    if not stamps or any(stamp is None for stamp in stamps) or len({stamp.date() for stamp in stamps}) != 1:
        return None
    return int((max(stamps) - min(stamps)).total_seconds() // 60)


def within_tolerance(values):
    spread = spread_minutes(values)
    return spread is not None and spread <= TOLERANCE_MINUTES


def earliest(values):
    """Самое раннее время, если все значения укладываются в допуск; иначе None."""
    values = list(values)
    if not within_tolerance(values):
        return None
    return min(values, key=moment)


def later_within(old, new):
    """Новое время позже прежнего, того же дня и не больше чем на 30 минут: такой «подъём» опасен качанием."""
    spread = spread_minutes([old, new])
    return spread is not None and 0 < spread <= TOLERANCE_MINUTES and moment(new) > moment(old)


def explain(values, chosen):
    """Строка для журнала и доказательств: какие были времена, какое взято и почему."""
    shown = ', '.join(sorted({value[11:] for value in values}))
    return (f'Источники расходятся не больше чем на {TOLERANCE_MINUTES} минут ({shown}); '
            f'по решению владельца от 22.12.2026 взято более раннее: {chosen[11:]}')
