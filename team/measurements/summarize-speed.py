"""Reproduce the baseline comparison from the safe numeric exports; no network."""
import json
import statistics
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = set('stage action kind cold result ms serverMs lockWaitMs config open recovery people catalog marks journal persist snapshot'.split())
FAST = set('points fastRead fastWrite commit history summary'.split())

def load(filename, stage):
    data = json.loads((HERE / filename).read_text(encoding='utf-8'))
    assert set(data) == {'series'}
    for item in data['series']:
        assert set(item) == {'label', 'version', 'device', 'rows'}
        assert item['version'] == 1 and item['device'] in ('Desktop', 'Android')
        for row in item['rows']:
            assert set(row) == BASE | (FAST if stage == 1 else set())
            assert all(type(v) is int and -1 <= v <= 10**12 for v in row.values())
            assert row['stage'] == stage and row['action'] in (1, 2, 3)
            assert row['kind'] in (0, 1, 2) and row['result'] in (0, 1, 2)
            assert row['cold'] in (0, 1) and row['ms'] >= 0
    return data['series']

before = load('speed-before-2026-12-08.json', 0)
after = load('speed-after-2026-12-09.json', 1)
assert len(after) == 4
all_rows = [r for s in after for r in s['rows']]
assert len(all_rows) == 378
assert [sum(r['result'] == n for r in all_rows) for n in (1, 0, 2)] == [361, 14, 3]

def successful(rows):
    return [r for r in rows if r['result'] == 1]

def median(rows, key):
    values = [r[key] for r in successful(rows) if r[key] >= 0]
    return statistics.median(values) if values else None

def seconds(value):
    return '—' if value is None else str((Decimal(str(value)) / 1000).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)).replace('.', ',')

def stats(rows):
    return [sum(r['result'] == n for r in rows) for n in (1, 0, 2)]

def match(item):
    return next((s for s in before if s['label'] == item['label']), None)

lines = ['# Этап 4: замеры «после», 9 декабря 2026', '',
    'Базовая серия **без пробуждения**. Быстрый режим Properties действительно используется: ответы содержат новые числовые части fastRead/commit/history. Цели полного подтверждения ≤2,5 с, скрипта записи ≤0,8 с и первого входа ≤3 с по этой выборке не достигнуты. Это итог доступных наблюдений, а не выполнение требования пяти холодных входов для каждого устройства.', '',
    'Исходные данные: [после](measurements/speed-after-2026-12-09.json), [до](measurements/speed-before-2026-12-08.json). Пересчёт: `python team/measurements/summarize-speed.py`. Данные содержат только числовые поля панели, тип устройства и описание условий владельцем. Ников, ключей, URL и идентификаторов участников/забегов нет.', '',
    'Полные файлы Android заменили обрезанные первые выгрузки целиком: их начальные строки совпали. Повторные снимки не складывались. Всего **378 действий: 361 успешное, 14 ошибок, 3 отменённых**. Отменённое действие (result=2) не считается ошибкой хранения или успехом. Неуспехи исключены только из медиан успешных действий и отдельно перечислены ниже.', '',
    '## Сохранение: до → после', '',
    'Секунды; медианы успешных постановок и снятий «Хочу» и «Купил слот» объединены. Успех/ошибка/отмена — число попыток «после».', '',
    '| Серия | Успех / ошибка / отмена | Полное время до → после | Скрипт до → после | Максимум успешного ожидания после |',
    '|---|---:|---:|---:|---:|']
for s in after:
    rows = [r for r in s['rows'] if r['action'] in (2, 3)]
    old = match(s)
    old_rows = [r for r in old['rows'] if r['action'] in (2, 3)] if old else []
    lines.append(f"| {s['label']} | {' / '.join(map(str, stats(rows)))} | {seconds(median(old_rows, 'ms'))} → {seconds(median(rows, 'ms'))} | {seconds(median(old_rows, 'serverMs'))} → {seconds(median(rows, 'serverMs'))} | {seconds(max(r['ms'] for r in successful(rows)))} |")
lines += ['',
    'Opera «до» была в Wi-Fi, «после» — в мобильной сети; прямого сравнения для неё нет. Сеть ПК по-прежнему не уточнена. Владелец подтвердил: все десять ошибок сохранения ПК возникли в быстрых сериях. Успешные одиночные и быстрые действия панель не различает, поэтому их невозможно честно разделить задним числом; таблица описательная, не контролируемый тест отдельных нажатий. Число замеров постановок/снятий и типов отметок до и после различается.', '',
    '## Вход и простой', '',
    '| Серия | Повторный вход: успех / ошибка | Медиана повторного входа до → после | Скрипт повторного входа после | Первые входы после простоя, полные времена | Скрипт этих первых входов |',
    '|---|---:|---:|---:|---:|---:|']
for s in after:
    rows = [r for r in s['rows'] if r['action'] == 1 and not r['cold']]
    cold = [r for r in s['rows'] if r['action'] == 1 and r['cold'] and r['result'] == 1]
    old = match(s)
    old_rows = [r for r in old['rows'] if r['action'] == 1 and not r['cold']] if old else []
    lines.append(f"| {s['label']} | {' / '.join(map(str, stats(rows)[:2]))} | {seconds(median(old_rows, 'ms'))} → {seconds(median(rows, 'ms'))} | {seconds(median(rows, 'serverMs'))} | {'; '.join(seconds(r['ms']) for r in cold)} | {'; '.join(seconds(r['serverMs']) for r in cold)} |")
lines += ['',
    'Первых входов отмечено 2/2/3/1 вместо пяти на каждую серию. Признак «после простоя» владелец выставляет вручную; длительность простоя внутри JSON не записана. Холодные наблюдения показываются поштучно, без вывода об устойчивой медиане. Цель ≤3 с относится к первому входу, а не к более быстрым повторным входам.', '',
    'На ПК первые входы заняли 22,121 и 37,251 с при времени скрипта 0,937 и 0,971 с. Полное время входа начинается с навигации и включает документ, выполнение страницы, сеть, запуск среды, перенаправление и отображение. Разность с serverMs не позволяет приписать всё ожидание именно Google. Подробных браузерных фаз в этих выгрузках нет.', '',
    '## Ошибки и отмены', '',
    '| Серия | Сохранение: ошибки, полное время | Вход: ошибки, полное время | Отменённые действия |',
    '|---|---|---|---:|']
for s in after:
    failures = [r for r in s['rows'] if r['result'] == 0]
    writes = [r for r in failures if r['action'] in (2, 3)]
    reads = [r for r in failures if r['action'] == 1]
    lines.append(f"| {s['label']} | {'; '.join(seconds(r['ms']) for r in writes) or 'нет'} | {'; '.join(seconds(r['ms']) for r in reads) or 'нет'} | {sum(r['result'] == 2 for r in s['rows'])} |")
lines += ['',
    'У Comet одна ошибка снятия покупки: 20,438 с, serverMs отсутствует. Её нельзя автоматически отнести к той же причине, что быстрые серии ПК: условия владелец для неё не уточнял. У Chrome/Opera Android ошибок сохранения нет, но в каждой серии есть одна ошибка входа. Во всех 14 ошибках время скрипта отсутствует; это не доказывает, что сервер не выполнил действие или не работал. Кодов отказа нет в безопасном числовом экспорте; причины ошибок и неизвестный исход требуют отдельной проверки. Отмены могут возникать при смене желания, выходе или отмене операции и не доказывают отказ сервиса.', '',
    '## Что осталось в серверном времени', '',
    '| Серия | Чтение архивного журнала: запросов / успешных записей | Медиана чтения архива | Медиана фиксации Properties | Медиана ожидания блокировки |',
    '|---|---:|---:|---:|---:|']
for s in after:
    rows = successful([r for r in s['rows'] if r['action'] in (2, 3)])
    lines.append(f"| {s['label']} | {sum(r['history'] >= 0 for r in rows)} / {len(rows)} | {seconds(median(rows, 'history'))} | {seconds(median(rows, 'commit'))} | {seconds(median(rows, 'lockWaitMs'))} |")
lines += ['',
    'Во всех 293 успешных сохранениях измерено history: текущий обработчик включает этот таймер только при чтении «Журнала» из таблицы после промаха временного кэша. Это конкретная оставшаяся работа, которую простое пробуждение кэша участников не устранит. Возможны вытеснение кэша, смена версии архива или превышение внутреннего порога размера кэшируемой истории; эти данные не различают причины. Медианы частей нельзя складывать как длительность одного типичного запроса. commit отсутствует у распознанных повторов; пропуски не заменяются нулём.', '',
    '## Решение и следующий этап', '',
    'Properties ускорил собственную обработку относительно исходной выборки, но цели пока не достигнуты. Обоснований объявлять переезд единственным оставшимся способом нет: на пути сохранения осталось подтверждённое чтение таблицы, а внешнее ожидание не разделено на фазы. Переезд в Яндекс Облако не начинается; ожидаемые миллисекунды и стоимость миграции без выбранного контура и доказанной причины не выдаются за расчёт.', '',
    'По поручению владельца следующий отдельный этап — «Пробуждение», после этой серии «После». Сохранённый набор остаётся базой без пробуждения; новые результаты не дописывать в него. Лёгкий запрос прогревает участников, без ключа в URL и без записи таблицы/журнала, не чаще раза за пять минут при входе/возврате вкладки, с тихим отказом и без ожидания первого нажатия. В диагностике отдельно различать успешное завершение пробуждения до первого действия, незавершённый запрос и отсутствие/неуспех пробуждения. Это проверяемая гипотеза, не обещание убрать холодный старт.', '',
    'Отдельные следующие задачи: выяснить постоянное чтение архивной истории и причину неуспешных запросов, не ослабляя идемпотентность/лимит частоты; при сохранении больших задержек входа разделить загрузку документа и фазы запроса. Смена серверного хранения повторов и дополнительные исправления не включены в PR отчёта.', '',
    '## Действия владельца', '',
    'Для этого отчёта Apps Script, ключи, свойства и развёртывание менять не нужно. После завершения замеров выключите TEAM_TIMING (значение «нет»); исполнитель состояние свойства не проверял. Не удаляйте «Журнал» и служебные свойства ради ускорения. Сохранён безопасный возврат через меню «Забеги → Вернуться в режим таблицы» либо функцию disableTeamFastStore, а не ручную смену TEAM_STORE. Подробности — [переход и откат](SPEED-STAGE3.md).', '',
    '## Действия по отдельности', '',
    '| Серия | Действие | Успех / ошибка / отмена после | Полное время до → после | Скрипт до → после | Максимум успешного ожидания после |',
    '|---|---|---:|---:|---:|---:|']
for s in after:
    old = match(s)
    for action, kind, label in [(2, 1, 'Поставить «Хочу»'), (3, 1, 'Снять «Хочу»'), (2, 2, 'Поставить покупку'), (3, 2, 'Снять покупку')]:
        rows = [r for r in s['rows'] if r['action'] == action and r['kind'] == kind]
        old_rows = [r for r in old['rows'] if r['action'] == action and r['kind'] == kind] if old else []
        lines.append(f"| {s['label']} | {label} | {' / '.join(map(str, stats(rows)))} | {seconds(median(old_rows, 'ms'))} → {seconds(median(rows, 'ms'))} | {seconds(median(old_rows, 'serverMs'))} → {seconds(median(rows, 'serverMs'))} | {seconds(max(r['ms'] for r in successful(rows)))} |")
lines += ['', '## Проверка отчёта', '',
    'Пересчёт проверяет точный состав разрешённых числовых полей, типы, stage=1, результаты и размеры выборок. Проверены 378 исходных строк, разделение 361/14/3, совпадение префиксов полных файлов с прежними выгрузками и отсутствие двойного учёта. Сам отчёт не меняет работу сайта, не подтверждает устранение ошибок и не закрывает недостающие холодные наблюдения.', '']

report = '\n'.join(lines)
target = HERE.parent / 'SPEED-STAGE4-REPORT.md'
target.write_text(report, encoding='utf-8')
print(f'{len(all_rows)} rows: 361 success / 14 failure / 3 cancelled; report: {target.name}')
