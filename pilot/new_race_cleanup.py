"""Приведение новой автоматической карточки к виду каталога.

Площадки регистрации отдают название заглавными буквами и с годом, организатора —
юрлицом, а регион не указывают. Здесь — только детерминированные правила без догадок:
одинаковая карточка источника всегда даёт одинаковую строку каталога (это проверяет
``new_races.verify_card``).
"""
from functools import lru_cache
import json
import re
from pathlib import Path

PLACE_REGIONS = Path(__file__).with_name('place_regions.json')
UNKNOWN_REGION = 'RU'
CYRILLIC = 'А-Яа-яЁё'
_WORD = re.compile(r'[A-Za-z' + CYRILLIC + r'0-9]+(?:[-’\'][A-Za-z' + CYRILLIC + r'0-9]+)*')


def _fold(text):
    return str(text or '').casefold().replace('ё', 'е')


def guillemets(text):
    """Прямые кавычки площадки → «ёлочки»: в таблице стартов " в начале поля ломает чтение строки."""
    return re.sub(r'(^|[\s(«])"(?=\S)', r'\1«', str(text or '')).replace('"', '»')


def _contains(text, phrase):
    """Целое слово или фраза: «Омск» не совпадает с «Томск», «Киров» — с «Кировск»."""
    pattern = r'(?<![0-9a-zа-я-])' + re.escape(_fold(phrase)) + r'(?![0-9a-zа-я-])'
    found = re.search(pattern, _fold(text))
    return found.start() if found else None


@lru_cache(maxsize=1)
def _place_rules():
    value = json.loads(PLACE_REGIONS.read_text(encoding='utf-8'))
    if value.get('version') != 1:
        raise ValueError('Invalid place regions')
    return value


def region_code(place):
    """Код региона по явному названию региона или города в месте старта, иначе ``RU``."""
    rules = _place_rules()
    named = {code for code, names in rules['regions'].items() if any(_contains(place, n) is not None for n in names)}
    if len(named) == 1:
        return named.pop()
    if len(named) > 1:
        return UNKNOWN_REGION
    found = []
    for code, names in rules['cities'].items():
        for name in names:
            position = _contains(place, name)
            if position is not None:
                found.append((position, -len(name), code))
    return min(found)[2] if found else UNKNOWN_REGION


_STREET = re.compile(r'(?:\bул(?:ица)?\.?\s|\bулица\b|\bшоссе\b|\bпроспект\b|\bпр-т\b|\bпереулок\b|\bпер\.\s|'
                     r'\bбульвар\b(?=.*\d)|\bдом\b|\bд\.\s*\d|\bстр\.?\s*\d|\bкорп|\d+\s*[а-яa-z]?$|^\d{6}$)', re.I)


def place_name(place):
    """Место для карточки: населённый пункт и короткое уточнение, без «г.», индекса, улицы и дома.

    Регион сайт дописывает сам, поэтому отдельная часть с названием субъекта убирается.
    «Республика Башкортостан, г. Нефтекамск» → «Нефтекамск»;
    «г. Москва, Ленинградское шоссе дом 25 а стр 24» → «Москва».
    """
    text = re.sub('[\u200b-\u200d\u2060\ufeff]', '', str(place or ''))  # невидимые символы площадки
    text = ' '.join(text.replace('_', ',').split())
    text = re.sub(r'"([^"]+)"', r'«\1»', text).replace(' - ', ' — ')
    # «Солонешенский районе с. Солонешное» (22.12.2026): район и село, слипшиеся без запятой, и лишнее «е».
    text = re.sub(r'(?i)\b(район)е?\s+(?=(?:с|д|п|х|ст)\.\s*[^\W\d_])', r'\1, ', text)
    regions = {_fold(n) for names in _place_rules()['regions'].values() for n in names}
    if ' · ' in text and any(r.startswith(_fold(text.rsplit(' · ', 1)[1])) for r in regions):
        text = text.rsplit(' · ', 1)[0]  # «Ростов-на-Дону · Ростовская»
    kept, notes, after_street = [], [], False
    for part in (p.strip() for p in text.split(',')):
        if not part:
            continue
        if after_street:  # «Улица Гагарина, 4 с. Красный Партизан»: номер дома, слипшийся с селом
            part = re.sub(r'^\d+[а-яa-z]?(?:/\d+)?\s+(?=[^\W\d_])', '', part, flags=re.I)
        bare = re.sub(r'\s*\([^()]*\)', '', part).strip()
        after_street = bool(_STREET.search(bare))
        if after_street:
            notes += re.findall(r'\(([^()]+)\)', part)  # «26А (Дали-Видали)» → «Дали-Видали»
            continue
        part = re.sub(r'^с\.\s*', 'село ', part)
        part = re.sub(r'^(?:г\.|город)\s*', '', part, flags=re.I).strip()
        part = re.sub(r'^([А-ЯЁ][а-яё]{3,})\.$', r'\1', part)  # «г. Пермь., поселок Гамово»
        lead = next((r for r in regions if _fold(part).startswith(r + ' ')), None)
        if lead:
            part = part[len(lead):].strip()  # «Алтайский край Курьинском районе…» без запятой
        if _fold(part) in regions:
            continue
        kept.append(part)
    result = ', '.join(kept + ['«' + n + '»' for n in notes if n not in ' '.join(kept)])
    return result or ' '.join(str(place or '').split())


_INVISIBLE = re.compile('[\u0000-\u001f\u007f\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u2064\ufeff]')


def place_problems(place):
    """Почему очищенное место нельзя показать без человека (пустой список — можно).

    Страховка на случай, когда площадка пришлёт адрес, который очистка не предусмотрела:
    такая карточка уходит в недельный список, а не на сайт.
    «Улица Гагарина, 4 с. Красный Партизан» однажды превратилось в «4 с. Красный Партизан».
    """
    shown = place_name(place)
    problems = []
    if _INVISIBLE.search(shown):
        problems.append('невидимые символы')
    if re.match(r'\d', shown):
        problems.append('начинается с цифры')
    if any(_STREET.search(re.sub(r'\s*\([^()]*\)', '', part).strip()) for part in shown.split(',')):
        problems.append('остался адрес')
    if len(shown) > 90:
        problems.append('слишком длинное')
    if _is_shouting(shown, 0.8):
        problems.append('заглавными буквами')
    return problems

def addition_summary(row):
    """«Нижегородская область · организатор: Рейтинг спорт» — для текста автоматического PR и новостей.

    Владелец одним взглядом видит странную карточку и может ответить «откатить N».
    """
    from work.organizer_data import OrganizerRegistry
    columns = row.split('|')
    names = _place_rules()['regions'].get(columns[3]) or _place_rules()['cities'].get(columns[3])
    region = names[0] if names else 'регион не определён'
    registry = OrganizerRegistry.load()
    parts = [p for p in re.split(r'\s+/\s+', columns[10]) if p.strip()]
    shown = [e['name'] for e in registry.resolve(columns[10])]
    if not shown:
        org = 'частное лицо, на сайте не показывается' if any(registry.private(p) for p in parts) else 'не указан'
    else:
        org = ' / '.join(shown)
    return f'{region} · организатор: {org}'


def _districts(text):
    """Районы Москвы из нескольких слов: «Чертаново Южное», а не «Чертаново южное»."""
    for name in _place_rules().get('districts', []):
        text = re.sub(r'(?<![\w-])' + re.escape(name).replace('ё', '[её]').replace('Ё', '[ЕЁ]') + r'(?![\w-])', name, text, flags=re.I)
    return text


def _hyphenated():
    """Составные названия мест в их обычном написании: «Фили-Давыдково», «Ростов-на-Дону»."""
    rules = _place_rules()
    names = [*rules.get('hyphenated', []), *(n for kind in ('cities', 'regions') for group in rules[kind].values() for n in group)]
    return {_fold(w): w for n in names for w in _WORD.findall(n) if '-' in w}


PROPER_WORDS = ('дисней', 'тимон', 'пумба')  # имена собственные, не связанные с местом


def _proper_nouns(place):
    """Слова, которые пишутся с заглавной: города, регионы одним словом и их падежные формы."""
    rules = _place_rules()
    names = [n for group in rules['cities'].values() for n in group]
    names += [n for group in rules['regions'].values() for n in group if ' ' not in n]
    words = {_fold(w) for n in names for w in _WORD.findall(n)}
    words.update(PROPER_WORDS)
    words.update(_fold(w) for w in _WORD.findall(place or '') if w[:1].isupper() and not w.isupper())
    stems = {w[:5] for w in words if len(w) >= 6 and not re.search('[a-z]', w)}
    return words, stems


def _proper(word, proper):
    words, stems = proper
    folded = _fold(word)
    return folded in words or (len(folded) >= 6 and folded[:5] in stems)


def _is_shouting(text, share=1.0):
    letters = re.findall('[' + CYRILLIC + ']', text)
    return len(letters) >= 4 and sum(letter.isupper() for letter in letters) >= share * len(letters)


SHORT_WORDS = {'и', 'в', 'во', 'на', 'по', 'до', 'за', 'от', 'из', 'к', 'ко', 'с', 'со', 'у', 'о', 'об', 'для', 'при', 'под', 'над', 'без', 'про', 'бег', 'ии', 'км'}


def _sentence_case(text, proper, brand=False):
    """Кириллица заглавными → обычный регистр; латиница (бренды) не трогается.

    В названии-бренде с латиницей («IRONLADY СИРИУС», «МАРИЙ ФОРЕСТ RUN») меняются
    только названия городов и регионов, остальные слова остаются как у организатора.
    """
    result, start, hyphenated = [], True, _hyphenated()
    for piece in re.split(r'(\s+)', text):
        if not piece or piece.isspace():
            result.append(piece)
            continue
        def word(match):
            nonlocal start
            value = match.group(0)
            # Короткие слова без гласных или из 2–3 букв, кроме предлогов, — сокращения: «ФСО», «СК».
            abbreviation = value.isupper() and (len(value) <= 3 and _fold(value) not in SHORT_WORDS
                                                or not re.search('[АЕЁИОУЫЭЮЯ]', value) and _fold(value) not in SHORT_WORDS)
            if _fold(value) in hyphenated:
                value = hyphenated[_fold(value)]
            elif re.search('[' + CYRILLIC + ']', value) and not re.search('[A-Za-z]', value) and not abbreviation:
                lower = value.lower()
                prefix = match.string[:match.start()]
                if brand:
                    if _proper(value, proper):
                        value = lower[:1].upper() + lower[1:]
                else:
                    capital = start or _proper(value, proper) or bool(re.search(r'[«"(]$', prefix))
                    value = lower[:1].upper() + lower[1:] if capital else lower
            start = False
            return value
        piece = _WORD.sub(word, piece)
        result.append(piece)
        if re.search(r'[.!?]$', piece):
            start = True
    return ''.join(result)


_PICTOGRAPHS = re.compile('[\U0001F000-\U0001FAFF\u2600-\u27bf\ufe0f\u200d]')
_ROMAN = re.compile(r'\b(?=[ХXIVL]*[XIVL])(?=[XIVL]*Х)[ХXIVL]{2,}\b')
_DAY_MONTH = r'(?:0?[1-9]|[12]\d|3[01])\.(?:0[1-9]|1[0-2])'
# Только с годом: короткое «… 07.01.» в каталоге оставлено вручную.
_DATE_TAIL = re.compile(r'[\s,]+(?:' + _DAY_MONTH + r'(?:\.20\d\d)?\s*[-–—]\s*)?' + _DAY_MONTH + r'\.20\d\d\.?\s*$')
# «… 14 - 15 августа»: только диапазон дней; «Забег 9 мая» остаётся названием.
_DAYS_TAIL = re.compile(r'[\s,]+\d{1,2}\s*[-–—]\s*\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|'
                        r'августа|сентября|октября|ноября|декабря)\.?\s*$', re.I)


def race_name(name, place=''):
    """Название без года сезона, без повтора города в хвосте и без сплошных заглавных."""
    text = guillemets(re.sub(r'\s+', ' ', str(name or '')).strip())
    original = text
    text = ' '.join(_PICTOGRAPHS.sub(' ', text).split())
    text = _ROMAN.sub(lambda m: m[0].replace('Х', 'X'), text)  # «ХXVIII»: русская Х в римском числе
    text = _DATE_TAIL.sub('', text)  # «… г. Самара 2027 12.06.2027», «… 17.07 - 18.07.»: дата стоит в своей колонке
    text = re.sub(r'\s*[-–—]?\s*\b2027\b\s*(?:г\.?|года?)?', ' ', text)
    text = re.sub(r'\s+([,.!?»)])', r'\1', text)
    text = re.sub(r'\s+_\s+', ' — ', text)  # «ФЕСТИВАЛЬ БЕГА _ 7 день» на RussiaRunning
    text = re.sub(r'\s+', ' ', text).strip(' -–—,')
    text = _DAYS_TAIL.sub('', text)
    city = re.search(r'[\s,–—-]+(?:город|г\.)\s*([' + CYRILLIC + r'][' + CYRILLIC + r'\- ]+)$', text)
    if city and _contains(place, city.group(1).strip()) is not None:
        text = text[:city.start()].strip(' -–—,')
    # Почти всё заглавными, кроме хвоста вроде «7 день», — тоже крик (18.12.2026).
    if _is_shouting(text, 0.8):
        brand = bool(re.search(r'\b[A-Z]{2,}\b', text))
        text = _districts(_sentence_case(text, _proper_nouns(place), brand))
    return text or original


_LEGAL = r'(?:АНО\s+ДО|АНО|ООО|ОАО|ПАО|ЗАО|АО|НКО|РОО|МОО|ОО|ГБУ|ГАУ|МБУ|МАУ|МКУ|ФГБУ|ИП)'


def organizer_name(name):
    """Неизвестный реестру организатор: без формы собственности и без сплошных заглавных."""
    text = guillemets(re.sub(r'\s+', ' ', str(name or '')).strip())
    original = text
    text = re.sub(r'^' + _LEGAL + r'\s+', '', text)
    text = re.sub(r'\s+' + _LEGAL + r'$', '', text).strip(' ,')
    if re.fullmatch(r'«[^«»]+»', text):
        text = text[1:-1]
    if _is_shouting(text):
        words = text.split(' ')
        person = 2 <= len(words) <= 3 and re.search(r'(?:ович|евич|ич|овна|евна|ична|инична)$', _fold(words[-1]))
        if person:
            text = ' '.join(w[:1].upper() + w[1:].lower() for w in words)
        else:
            text = _sentence_case(text, _proper_nouns(''))
    return text or original


_UNIT = re.compile(r'(\d+(?:[.,]\d+)?)\s*(км|километр(?:а|ов)?|метр(?:а|ов)?|м)(?![а-яё])', re.I)
_TAIL = re.compile(r'^(.*?\d\s*(?:км|м|метр\w*|километр\w*))\.\s+\S.*$', re.I)


_STATED = re.compile(r'\s*\(\s*(\d+(?:[.,]\d+)?)\s*(?:км|km)(?![а-яё]).*$', re.I)


def _km_text(km):
    return f'{round(km * 1000):d} м' if km < 1 else f'{km:g}'.replace('.', ',') + ' км'


_N = r'(\d{1,2})'
_AGE = [  # (шаблон, как получить (min, max)); проверяются по порядку
    (re.compile(r'\(?\s*' + _N + r'\s*[-–]\s*\d{1,2}\s*(?:лет\s*)?;\s*\d{1,2}\s*[-–]\s*' + _N + r'\s*лет\s*\)?', re.I), lambda m: (int(m[1]), int(m[2]))),
    (re.compile(r'\(?\s*' + _N + r'\s*[-–]\s*' + _N + r'\s*(?:лет|года?)\s*\)?', re.I), lambda m: (int(m[1]), int(m[2]))),
    (re.compile(r'\(?\s*(?:с|от)\s+' + _N + r'\s*(?:лет|года?)\s*\)?', re.I), lambda m: (int(m[1]), None)),
    (re.compile(r'\(?\s*до\s+' + _N + r'\s*(?:лет|года?)\s*\)?', re.I), lambda m: (None, int(m[1]))),
    (re.compile(r'\(?\s*' + _N + r'\s*\+(?:\s*лет)?\s*\)?', re.I), lambda m: (int(m[1]), None)),
]
_KIDS_GENERIC = {'детский забег', 'детский старт', 'детский', 'детская дистанция'}


def split_age(name):
    """Отделить возраст от названия дистанции: «10 км (с 16 лет)» → («10 км», 16, None).

    Возраст — факт про допуск, ему место в отдельных полях minAge/maxAge, а не в названии.
    Если возраста нет, возвращает (name, None, None).
    """
    text = ' '.join(str(name or '').split())
    text = re.sub(r'\(\s*возраст\w*\s*:?\s*(?=\d|[сc] |от |до )', '(', text, flags=re.I)
    for pattern, ages in _AGE:
        if match := pattern.search(text):
            low, high = ages(match)
            # Шаблон мог забрать одну скобку из пары: «(дети до 12 лет)», «(с 16 лет, мужчины)».
            found = match[0]
            opened, closed = '(' in found, ')' in found
            left = ' (' if opened and not closed and ')' in text[match.end():] else ' '
            right = ') ' if closed and not opened and '(' in text[:match.start()] else ' '
            rest = (text[:match.start()].rstrip() + left + right.lstrip(' ') + text[match.end():].lstrip()).strip()
            rest = re.sub(r'\(\s*[·,;]?\s*', '(', re.sub(r'\s*[·,;]?\s*\)', ')', rest))
            rest = rest.replace('()', '').strip()
            if re.search(r'детск', rest, re.I):  # «Детский забег (дети)» — повтор
                rest = re.sub(r'\s*\((?:для\s+)?(?:дети|детей)\)', '', rest, flags=re.I)
            rest = re.sub(r'\s*[·,]\s*$', '', re.sub(r'^\s*[·,]\s*', '', rest)).strip()
            rest = re.sub(r'\s+[·,]\s+[·,]\s+', ' · ', rest)
            if low is not None and high is not None and low > high:
                return text, None, None
            return rest or text, low, high
    return text, None, None


def course_fields(name, km, kids=False):
    """Поля показа для дистанции: label (если отличается от name), minAge, maxAge."""
    rest, low, high = split_age(name)
    if kids and rest.casefold() in _KIDS_GENERIC:
        rest = ''  # под подзаголовком «Детские старты» хватает длины
    label = course_label(rest, km, kids) if rest else _km_text(km)
    fields = {}
    if label != name:
        fields['label'] = label
    if low is not None:
        fields['minAge'] = low
    if high is not None:
        fields['maxAge'] = high
    return fields


def common_platform_time(slots):
    """Одно время у двух и более дистанций — обычно начало мероприятия, а не их старт."""
    times = [s['time'] for s in slots if s.get('time')]
    return times[0] if len(times) >= 2 and len(set(times)) == 1 else None


_TARIFF = re.compile(r'\s*[-–—(]*\s*(?<![\w-])(эконом|оптимум|стандарт|премиум|vip)(?![\w-])\)?', re.I)


def tariff_name(name):
    """Название дистанции без слова тарифа: «7 км индивидуальное участие ЭКОНОМ» → «7 км»."""
    text = _TARIFF.sub('', str(name or ''))
    return ' '.join(re.sub(r'индивидуальное участие', '', text, flags=re.I).split())


def tariff_variants(slots):
    """Тарифы одной дистанции площадка заводит отдельными строками.

    Возвращает {код оставленного варианта: коды повторов}. Остаётся самый дешёвый,
    при равенстве — «эконом».
    """
    groups = {}
    for slot in slots:
        if _TARIFF.search(slot['name']):
            key = (_fold(tariff_name(slot['name'])), slot['km'], slot.get('date'),
                   slot.get('disciplineCode'), slot.get('audience'))
            groups.setdefault(key, []).append(slot)
    result = {}
    for group in groups.values():
        if len(group) > 1:
            kept = min(group, key=lambda s: (s.get('price', float('inf')), 'эконом' not in _fold(s['name']), s['code']))
            result[kept['code']] = sorted(s['code'] for s in group if s is not kept)
    return result


def course_label(name, km, kids=False):
    """Название дистанции для показа на сайте.

    Исходное `name` остаётся ключом: по нему автоматика узнаёт дистанцию на площадке,
    а календарь — уже выгруженные события. Здесь только убираем шум: рекламный хвост
    после дистанции, «12км» → «12 км», «500 метров» → «500 м», заглавные, «Забег 5 км»
    → «5 км», а у названия без числа дописываем длину («Льдина · 10 км»).
    """
    text = ' '.join(str(name or '').split())
    if not text:
        return ''
    # «5 К (6,2 км)» при дистанции 6,5 км: верим полю дистанции, а не названию.
    stated = _STATED.search(text)
    if stated and abs(float(stated[1].replace(',', '.')) - km) > 0.05:
        text = text[:stated.start()]
    else:
        stated = None
    if tail := _TAIL.match(text):
        text = tail.group(1)
    text = _UNIT.sub(lambda m: m.group(1).replace('.', ',') + ' ' +
                     ('км' if m.group(2).lower().startswith(('км', 'кило')) else 'м'), text)
    text = re.sub(r'(?<=\d)\.(?=\d)', ',', text)
    text = re.sub(r'(?<=\d)-(?=\d)', '–', text)
    text = re.sub(r'^Забег\s+(?=\d)', '', text)
    if kids:  # детские стоят под подзаголовком «Детские старты»
        text = re.sub(r'^Детский забег\s+(?=\d)', '', text)
    # «600 м» в начале названия детской дистанции при 300 м: верим полю дистанции.
    lead = kids and re.match(r'(\d+(?:,\d+)?) (км|м)(?![а-яё])', text)
    if (lead and abs(float(lead[1].replace(',', '.')) / (1000 if lead[2] == 'м' else 1) - km) > 0.05
            and not re.search(r'[+×*]|\d\s*(?:км|м)(?![а-яё])', text[lead.end():])):
        text = _km_text(km) + text[lead.end():]
    text = re.sub(r'\b[А-ЯЁ]{4,}\b', lambda m: m.group(0).capitalize() if m.start() == 0 else m.group(0).lower(), text)
    if stated or not re.search(r'\d', text):
        text += ' · ' + _km_text(km)
    return text
