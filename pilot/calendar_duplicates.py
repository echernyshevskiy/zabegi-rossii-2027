"""Находки, которые уже есть в календаре (29.12.2026).

Две степени уверенности. ``certain`` — совпали различающее название, день старта и место или регион:
находка закрывается. ``similar`` — что-то расходится или название из одних общих слов: находка остаётся
в списке с пометкой «Похоже на №…». Сравнение идёт только по уже известным данным, без запросов в сеть.
"""
from collections import namedtuple
from datetime import date
from functools import lru_cache
from html import unescape
import re
import unicodedata

Race = namedtuple('Race', 'id first last region name place title')
Match = namedtuple('Match', 'level races')

# Слова, которые сами по себе старт не различают: ими называют тысячи забегов.
GENERIC = frozenset('''забег пробег трейл трейлы trail кросс cross марафон marathon полумарафон half run running race
ультра ultra ультрамарафон ультратрейл горный mountain зимний winter весенний летний осенний ночной утренний
рождественский новогодний благотворительный женский детский семейный лыжный городской беговой бег бега фестиваль
fest cup кубок гонка backyard forest'''.split())
# Отбрасываются при сравнении: вежливые и рекламные слова.
FILLER = frozenset('''забег забеги пробег гонка горный т п пос пгт с д трейловый легкоатлетический традиционный международный всероссийский
открытый сберпрайм sberprime банк bank им имени в на по и г'''.split())
# Время года дописывают не все; различает его дата.
SEASONS = frozenset('весна осень лето зима зимний весенний летний осенний'.split())
# «Трейл» и «кросс» один источник пишет, другой нет. Марафон и полумарафон — разные старты.
SURFACE = frozenset('trail ультрамарафон кросс cross'.split())
# Другой формат или дистанция: слово только в одном из названий — не явный повтор.
FORMATS = frozenset('''ночной night детский дети kids женский семейный лыжный эстафета relay ходьба ходьбы скандинавская
марафон marathon полумарафон ультрамарафон'''.split())
# Одно слово латиницей и кириллицей; «ультратрейл» слитно сравнивается так же.
SPELLING = (('трейлы', 'trail'), ('трейл ', 'trail '), ('trails', 'trail'),
            ('аврора ', 'aurora '), ('зелран ', 'zelrun '))
# Сириус окружён Краснодарским краем, и источники пишут «Сочи».
NEIGHBOURS = ({'MOS', 'MOW'}, {'SPE', 'LEN'}, {'SIR', 'KDA'})
UNKNOWN = 'RU'
NEAR_DAYS = 3

_ROMAN = re.compile(r'(?<![\w-])(?=[IVXLХ])[IVXLХ]{1,7}(?![\w-])(?!\s+(?:этап|тур|день))')
_ORDINAL = re.compile(r'(?<![\w.,-])\d{1,3}\s*-?\s*(?:й|ый|ий|ой|я|ая|е|ое)(?![\w-])(?!\s+(?:этап|тур|день))', re.I)
_STAGE = re.compile(r'((?:этап|тур)\s*№?\s*)([IVXLХ]{1,7})(?![\w-])', re.I)
_TRANSLIT = str.maketrans(dict(zip('абвгдежзийклмнопрстуфхцчшщъыьэюя',
    'a b v g d e zh z i y k l m n o p r s t u f kh ts ch sh sch _ y _ e yu ya'.split())))


def _latin(word):
    return word.translate(_TRANSLIT).replace('_', '')


# Сравнение идёт латиницей, поэтому списки слов — в обоих написаниях.
GENERIC, FILLER, SEASONS, SURFACE, FORMATS = (words | {_latin(w) for w in words}
                                              for words in (GENERIC, FILLER, SEASONS, SURFACE, FORMATS))


@lru_cache(maxsize=None)
def _word_tuple(text):
    """Слова названия: без HTML-кодов, кавычек, регистра и значков над латинскими буквами."""
    text = unicodedata.normalize('NFC', unescape(text)).casefold().replace('ё', 'е')
    plain = []
    for char in text:
        base = unicodedata.normalize('NFD', char)[0]
        plain.append(base if base.isascii() else char)
    text = re.sub(r'[\'’`´]', '', ''.join(plain))
    text = ' '.join(re.sub(r'[\W_]+', ' ', text).split()) + ' '
    for written, common in SPELLING:
        text = text.replace(written, common)
    return tuple(text.split())


def _words(text):
    return list(_word_tuple(str(text or '')))


def _title(name):
    """Название без года и порядкового номера выпуска. Номер этапа серии остаётся."""
    text = unescape(str(name or ''))
    text = re.sub(r'(?<!\d)20[2-3]\d(?!\d)', ' ', text)
    text = re.sub(r'(?<![\d.,])[0-3]\d\.[01]\d\.?(?!\d)', ' ', text)  # дата в названии: «07.01.»
    text = _STAGE.sub(lambda m: m[1] + str(_arabic(m[2].upper())), text)  # «Этап II» — номер этапа, а не выпуска
    return _ORDINAL.sub(' ', _ROMAN.sub(' ', text))


def _arabic(roman):
    values = [{'I': 1, 'V': 5, 'X': 10, 'Х': 10, 'L': 50}[c] for c in roman]
    return sum(-v if v < after else v for v, after in zip(values, values[1:] + [0]))


def _variants(name):
    """Название целиком и его самостоятельные половины: «Близко-трейл — Blizko Trail»."""
    title = _title(name)
    parts = [p for p in re.split(r'\s+[—–·/|-]\s+|\s*[·|]\s*', title) if p.strip()]
    result = [_words(title)]
    if len(parts) > 1 and not any(re.fullmatch(r'\W*\d+\W*', p) for p in parts):
        result += [w for p in parts if _distinct(w := _words(p))]
    return [tuple(w for w in words if w not in FILLER) for words in result]


def _distinct(words):
    return {w for w in words if w not in GENERIC and w not in FILLER and w not in SEASONS and not w.isdigit()}


def _numbers(name):
    return {w for w in _words(_title(name)) if w.isdigit()}


@lru_cache(maxsize=None)
def _localities(place):
    """Населённые пункты из места находки, без региона и района."""
    from pilot.new_race_cleanup import _place_rules, place_name
    regions = {' '.join(_words(n)) for names in _place_rules()['regions'].values() for n in names}
    found = []
    for part in place_name(str(place or '').split(' · ', 1)[0]).split(','):
        words = _words(re.sub(r'\([^()]*\)', ' ', part))
        while words and words[0] in ('г', 'город', 'село', 'деревня', 'поселок', 'п', 'с', 'д', 'пгт', 'т', 'станица'):
            words = words[1:]
        text = ' '.join(words)
        if text and text not in regions and not re.search(r'район|округ|республик|област|край', text):
            found.append(tuple(words))
    return tuple(found)


def _slug_region(urls):
    """Регион из адреса карточки get.run: /races/europe/russia/leningradskaya/…"""
    from pilot.new_race_cleanup import _place_rules
    slugs = {m[1] for url in urls if (m := re.search(r'//get\.run/races/europe/russia/([a-z-]+)/', url or ''))}
    found = set()
    for code, names in _place_rules()['regions'].items():
        for name in names:
            words = [w for w in _words(name) if w not in ('область', 'республика', 'автономный', 'округ')]
            if '-'.join(_latin(w) for w in words) in slugs:
                found.add(code)
    return found.pop() if len(found) == 1 else UNKNOWN


def catalogue(rows):
    return [Race(int(r[0]), date.fromisoformat('2027-' + r[1]), date.fromisoformat('2027-' + (r[2] or r[1])),
                 r[3], r[8], r[9], _variants(r[8])) for r in rows]


@lru_cache(maxsize=None)
def _region(place):
    from pilot.primary_platforms import place_region
    return place_region(place)


def _place(place, urls, race):
    """(регионы не спорят и что-то общее есть; регионы явно разные; общий населённый пункт)."""
    region = _region(place)
    if region == UNKNOWN:
        region = _slug_region(urls)
    theirs = f" {' '.join(_words(race.place))} "
    latin = f" {' '.join(_latin(w) for w in _words(race.place))} "
    town = any(f" {' '.join(t)} " in theirs or f" {' '.join(t)} " in latin for t in _localities(place))
    known = region != UNKNOWN and race.region != UNKNOWN
    near = known and (region == race.region or {region, race.region} in NEIGHBOURS)
    conflict = known and not near
    return not conflict and (near or town), conflict, town


def _place_word(word, places):
    """«Казанский», «в Красноярске», «(Волгоград)» — повтор города из места старта."""
    word = _latin(word)
    return any(len(t) >= 5 and word.startswith(t[:max(5, len(t) - 3)])
               for p in places for town in _localities(p) for t in map(_latin, town))


def _names(mine, theirs, places):
    """exact — одно и то же название; partial — похожее; None — разные."""
    best = None
    for a in mine:
        for b in theirs:
            if not a or not b:
                continue
            a, b = [_latin(w) for w in a], [_latin(w) for w in b]  # «Kuntag» и «Кунтаг» — одно слово
            left, right = set(a), set(b)
            one, two = ''.join(a), ''.join(b)
            shared = _distinct(left) & _distinct(right)
            same = left == right or one == two or sorted(a) == sorted(b)
            if not same:
                # Разницу только в поверхности, сезоне или городе названием другого старта не считаем.
                extra = left ^ right
                spare = {w for w in extra if w in SEASONS or w in SURFACE or _place_word(w, places)}
                core = _distinct(left & right)
                one_side = left <= right or right <= left
                # «Таганай Trail» и «Зимний Таганай» отличаются с обеих сторон — это только похожее.
                same = (extra == spare and (one_side or not extra & SEASONS)
                        and any(not _place_word(w, places) for w in core))
                # Этап серии с тем же номером, дописано только место: «City Trail — 1» и «City Trail 1 Izmailovo».
                stage = {w for w in left if w.isdigit()}
                same = same or bool(shared and stage and stage == {w for w in right if w.isdigit()}
                                    and (left <= right or right <= left))
                # Из общих слов и города: «Рождественский полумарафон» и «… в Красноярске».
                if not same and not _distinct(left & right) and (
                        extra and all(_place_word(w, places) for w in extra) or one_side and len(left & right) >= 2):
                    best = best or 'generic'
            if same:
                if _distinct(left) | _distinct(right):
                    return 'exact'
                best = 'generic'
                continue
            bare = [{w for w in words if not _place_word(w, places)} for words in (left, right)]
            partial = (shared and (left <= right or right <= left or len(left & right) * 2 >= len(left | right)
                                   or all(bare) and (bare[0] <= bare[1] or bare[1] <= bare[0]) and _distinct(bare[0] & bare[1]))
                       or shared and all(w in SEASONS or w in SURFACE for w in left ^ right)
                       or min(len(one), len(two)) >= 8 and (one in two or two in one) and _distinct(left) and _distinct(right))
            if partial:
                best = best or 'partial'
    return best


def _complete(name, other, places):
    """Название целиком объяснено вторым: ни другого формата, ни своей половины после тире."""
    mine, theirs = ([_latin(w) for w in _variants(n)[0]] for n in (name, other))
    if ''.join(mine) == ''.join(theirs) or sorted(mine) == sorted(theirs):
        return True
    differ = (set(mine) ^ set(theirs)) & FORMATS
    if 'ultra' in mine and 'ultra' in theirs:
        differ.discard(_latin('ультрамарафон'))
    known = set(theirs) | {_latin(w) for p in places for w in _words(p)}
    return not differ and all(w in known or _place_word(w, places) for w in _distinct(set(mine)))


def _quoted(name):
    """Название в кавычках: «Зимний трейл «ЛосьТрейл»» называет старт именно так."""
    return [_words(''.join(groups)) for groups in re.findall(r'«([^«»]+)»|“([^“”]+)”|"([^"]+)"', _title(name))]


def _joined(words):
    return ''.join(_latin(w) for w in words).replace('treil', 'trail')


def _other_format(a, b):
    """Ночной, детский, женский и т. п. только с одной стороны, или марафон против полумарафона."""
    a, b = {_latin(w) for w in a}, {_latin(w) for w in b}
    half = _latin('полумарафон')
    ultra = {_latin('ультра'), _latin('ультрамарафон'), 'ultra'}
    lengths = {_latin('марафон'), 'marathon', half} | ultra
    kinds = [{'half' if w == half else 'ultra' if w in ultra else 'marathon' for w in side & lengths}
             for side in (a, b)]
    return bool((a ^ b) & (FORMATS - lengths)) or bool(kinds[0] and kinds[1] and not kinds[0] & kinds[1])


def _same_start(name, race, place, town, near):
    """Тот же день и город (регион), а названия различаются только общими словами (01.01.2027).

    Три случая: совпали различающие слова; совпало название в кавычках; оба названия из одних
    общих слов и города («Рождественский забег»), но это единственный такой старт в городе.
    """
    places = (place, race.place)
    # Находка — только целиком: половина «… — эстафета» или «… — Кремлёвский парк» теряет отличие.
    # У календаря годятся и половины («125 районов-марафонов — Крюково»).
    mine = _variants(name)[0]
    for theirs in race.title:
        if not mine or not theirs or _other_format(mine, race.title[0]):
            break
        distinct = [{_latin(w) for w in _distinct(set(words))} for words in (mine, theirs)]
        bare = [{w for w in words if not _place_word(w, places)} for words in distinct]
        if any(one == two and one and (town or near and len(one) >= 2) for one, two in (distinct, bare)):
            return True
        plain = [sorted(_latin(w) for w in words if not _place_word(w, places)) for words in (mine, theirs)]
        big = any(t in (('москва',), ('санкт', 'петербург')) for t in _localities(place))
        if town and not big and not any(bare) and len(_words(_title(name))) >= 2 and plain[0] and plain[0] == plain[1]:
            return True
    quoted = [_quoted(n) for n in (name, race.name)]
    if not any(quoted):
        return False
    mine, theirs = [[*q, _words(_title(n))] for q, n in zip(quoted, (name, race.name))]
    return any((town or near and len(a) >= 2) and _distinct(set(a)) and not _other_format(a, b)
               and _joined(a) == _joined(b) and not _other_format(_words(name), _words(race.name))
               for a in mine for b in theirs)


def find(name, day, place, races, *, urls=()):
    """Совпадение находки с календарём: ``Match('certain'|'similar', [номера])`` или ``None``."""
    from pilot.zabeg_series import MARKER
    try:
        day = date.fromisoformat(day)
    except (TypeError, ValueError):
        return None
    mine, numbers = _variants(name), _numbers(name)
    certain, similar, paired = [], [], []
    # «Ironlady и Manstar <город>» — одна находка на два старта календаря.
    combined = {'ironlady', 'manstar'} <= {_latin(w) for w in _words(name)}
    for race in races:
        gap = max((race.first - day).days, (day - race.last).days, 0)
        if gap > NEAR_DAYS:
            continue
        theirs = _numbers(race.name)
        if numbers and theirs and numbers != theirs:
            continue
        agrees, conflict, town = _place(place, urls, race)
        if combined and town and not gap and {'ironlady', 'manstar'} & {_latin(w) for w in _words(race.name)}:
            paired.append(race.id)
        series = bool(MARKER.search(name or '') or MARKER.search(race.name))
        if series and not town:
            continue
        # «Этап 2 Volen» и «Volen»: номер только с одной стороны не мешает, разные номера отсеяны выше.
        if not gap and not conflict and not series and _same_start(name, race, place, town, agrees):
            certain.append(race.id)
            continue
        kind = _names(mine, race.title, (place, race.place))
        if kind is None:
            continue
        if kind == 'exact' and not _complete(name, race.name, (place, race.place)):
            kind = 'partial'
        strong = max((len(_distinct(set(words))) for words in mine), default=0) >= 2
        if conflict:
            if kind == 'exact' and strong:
                similar.append((gap, 1, race.id))
        elif kind == 'exact' and agrees and not gap and numbers == theirs and not series:
            certain.append(race.id)
        elif (kind == 'exact' or kind == 'partial' and agrees) or town and not gap:
            # Похожее название в другом месте («Забег желаний» в Нягани и в Калининграде) не подсказка.
            similar.append((gap, kind != 'exact', race.id))
    if len(certain) == 1:
        return Match('certain', certain)
    if len(paired) == 2:
        return Match('certain', paired[:1])
    ranked = certain or [race_id for *_, race_id in sorted(similar)]
    return Match('similar', ranked[:2]) if ranked else None


_MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()


def label(races, ids):
    """«№11 «Dagestan Wild Trail» (9–11 апреля, Гуниб)»."""
    found = {r.id: r for r in races}
    texts = []
    for race_id in ids:
        race = found[race_id]
        first, last = race.first, race.last
        start = f'{first.day}' if first.month == last.month else f'{first.day} {_MONTHS[first.month - 1]}'
        days = f'{first.day} {_MONTHS[first.month - 1]}' if first == last else f'{start}–{last.day} {_MONTHS[last.month - 1]}'
        texts.append(f'№{race_id} «{race.name.replace("«", "").replace("»", "")}» ({days}, {race.place.split(",")[0]})')
    return ' или '.join(texts)


def same_find(first, second):
    """Две находки разных источников об одном старте: тот же день, город и различающее название."""
    if first['start'] != second['start'] or _numbers(first['race']) != _numbers(second['race']):
        return False
    towns = {t for t in _localities(first['place'])} & {t for t in _localities(second['place'])}
    if not towns:
        return False
    places = (first['place'], second['place'])
    return (_names(_variants(first['race']), _variants(second['race']), places) == 'exact'
            and _complete(first['race'], second['race'], places) and _complete(second['race'], first['race'], places))
