"""Правило описания забега в карточке (`description` в race_details.json).

Описание — 2–4 предложения своими словами о том, что это за старт: где проходит трасса, чем он
особенный, для кого. Факты, у которых есть свои поля (дата, цена, дистанции, время, регистрация),
в описание не пишутся. Источник фактов — `descriptionSource` со страницы организатора.
"""
import re

MIN_CHARS = 120
MAX_CHARS = 450
SENTENCES = (2, 4)
# Реклама, обращения к читателю, «уточняется» и служебные слова — не описание.
FORBIDDEN = [
    (r'уточня|не опубликован|уточнит|расхожд', 'служебная оговорка'),
    (r'невероятн|незабываем|уникальн|лучш[иаео]|самы[йеоа]|потрясающ|грандиозн|легендарн', 'рекламное слово'),
    (r'\b(?:вы|вас|вам|ваш[аеи]?|вашего|вашей|вашим|ваших|мы|нас|нам|наш[аеи]?|нашего|нашей|нашим|наших)\b',
     'обращение или речь от лица организатора'),
    (r'приглаша|спеши|регистрир|успей', 'призыв'),
    (r'\d[\d\s]*(?:₽|руб)', 'цена'),
    (r'https?://|www\.|@', 'ссылка или адрес'),
    (r'!', 'восклицание'),
    (r'\b202[67]\b', 'год сезона: он и так в календаре'),
]


def sentences(text):
    return [s for s in re.split(r'(?<=[.!?…])\s+(?=[«"(]?[А-ЯЁA-Z0-9])', text.strip()) if s]


def problems(text):
    found = []
    if not isinstance(text, str) or text != ' '.join(text.split()):
        return ['не строка или лишние пробелы и переносы']
    if not MIN_CHARS <= len(text) <= MAX_CHARS:
        found.append(f'длина {len(text)}, нужно {MIN_CHARS}–{MAX_CHARS} знаков')
    count = len(sentences(text))
    if not SENTENCES[0] <= count <= SENTENCES[1]:
        found.append(f'{count} предл., нужно {SENTENCES[0]}–{SENTENCES[1]}')
    if not re.search(r'[.…»)]$', text):
        found.append('нет точки в конце')
    lower = text.casefold()
    found += [reason for pattern, reason in FORBIDDEN if re.search(pattern, lower)]
    return found


def check_description(name, detail):
    found = problems(detail['description'])
    assert not found, (name, 'описание: ' + '; '.join(found))
    source = detail.get('descriptionSource')
    assert isinstance(source, str) and source.startswith('https://'), (name, 'описанию нужен descriptionSource https://')
