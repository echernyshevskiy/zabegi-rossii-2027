# Задачи: что сделано, что в работе, что можно взять

Общий список для владельца, исполнителя (Codex), Claude и всех, кто помогает с календарём.
Подробности — в PR по ссылке, здесь только суть. Список ведётся с 14 декабря 2026 года.

## Как вести

1. **Перед началом** прочитайте этот файл и [открытые PR](https://github.com/echernyshevskiy/zabegi-rossii-2027/pulls), чтобы не делать одно и то же дважды.
2. **Взяли задачу** — сразу откройте черновик PR с понятным названием. Открытый PR и означает «в работе».
3. **Рабочие PR этот файл не меняют**: все дописывали строки в одни и те же места, и PR конфликтовали между собой.
   Вместо этого добавьте в описание PR раздел «Для TASKS.md»: что сделано, что осталось, чего ждём.
4. **Файл обновляет Claude** отдельным PR после нескольких слияний, по этим разделам. Поэтому он может немного отставать от слитых PR.
5. Одна строка — одна задача, а не каждый PR. Автообновления календаря и обновления библиотек сюда не пишем.
6. Файл открыт всем: без имён частных лиц, контактов, паролей и ключей.

## В работе

| Задача | Кто | Где |
|---|---|---|
| Сейчас ничего | — | — |

## Можно взять

| Задача | Что известно |
|---|---|
| Остальные старты из разбора находок | [Отчёт](reviews/found-races-triage-2026-12-20.md): по ручному профилю остаётся 11 (не считая 2 февраля в Волгограде). Что добавлять, решает владелец |
| Уплотнить записи списка стартов | После [#475](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/475) первый файл при 500 стартах — около 155 КБ. Цель — меньше 125 КБ, без потери отметок |
| Строить содержимое карточки при раскрытии | Сейчас все карточки строятся сразу (около 30 тысяч элементов); фильтры и прокрутка на телефоне станут быстрее |
| Свернуть города ЗаБег.РФ в списке | Одна строка «ЗаБег.РФ — N городов», внутри обычные карточки. Номера, карта и отметки не меняются |
| Открытие регистрации HARD TRAIL: SWAMP, SAND, NIGHT (№54, 60, 63) | Сборщик сам её не заметит: ссылку на регистрацию нужно добавить в карточку. Можно научить его следить за страницами этапов ([#573](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/573)) |
| Правило «до 30 минут — раннее время» | Не действует, когда расходятся билет и положение (№308, ПСБ 5 км: пришлось поправить вручную). Решить, распространять ли ([#567](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/567)) |
| Новогодний забег в Краснодаре (№331), возраст | В положении 10 км — с 16 лет, в календаре не указано. Решает владелец ([#568](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/568)) |
| Лимиты №94 «Ирәмәл Ярыш» и №98 Alol Ultra Trail | Лимиты опубликованы, но сборщик не читает такие файлы с Яндекс Диска и Google Диска. Нужна его доработка, владелец пока отложил. У №98 на 10,9, 21 и 30 км положение и сайт расходятся. [Отчёт](reviews/trail-limits-2026-12-25.md) ([#602](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/602)) |
| №172 Рождественский забег в Ростове, 3,2 км | Есть на странице регистрации, в календаре нет. Добавлять ли короткую дистанцию, решает владелец ([#627](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/627)) |
| №334 «Контрольная десятка» в Ростове, 5 января | Старт в 09:00 найден на странице регистрации, но сборщик такую строку не читает, а ручное время не пройдёт проверку. Нужна доработка ([#627](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/627)) |
| Мелкие хвосты №113 и №331 | №113: в реестре прежняя редакция положения. №331: старая ссылка на положение во внутреннем поле, на сайте не видна ([#627](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/627)) |
| Вход из встроенного браузера Telegram | Владелец решил пока не делать |

## Ждём

| Задача | Чего ждём |
|---|---|
| Волгоград, забег в честь победы в Сталинградской битве, 2 февраля (находка 93) | Дистанции 10 и 5 км есть только у агрегатора; у организатора — одна дата. Нужно положение или страница регистрации |
| №79 «Осенний Павловский забег», время | В программе 10:40, на площадке 09:00. Разница больше 30 минут, нужно положение |
| Январские старты | №2 — место сбора, №140 — длины дистанций и цена, №114 — цены, №172 — цена, №275 — место и время, №290 — цены и окончательное время. [Отчёт](reviews/january-starts-2026-12-26.md) ([#508](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/508), [#627](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/627)) |
| «Пельменный кубок» (№168, 171, 173), время | Положение и страница регистрации называют разное время, на сайте показаны оба. Нужен ответ организатора или новое положение ([#628](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/628)) |
| №332 Рождественский забег в Волгограде, 1 км | В билете 1800 ₽, в описании с 26.12 — 2000 ₽. Сборщик ставит цену билета ([#628](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/628)) |
| №113 DAGRUN, выдача номеров | В положении два адреса в разных городах. Адрес убран из карточки до ответа организатора ([#627](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/627)) |
| №10 «Бештаугорский Крест», 3–4 апреля | Место старта. Стоит на прежней точке в Пятигорске, у зимнего старта она оказалась в 4 км от настоящей ([#608](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/608)) |
| Время старта: города ЗаБег.РФ, Завидово (№162, №163), IRONLADY Нижний Новгород (№161) | ЗаБег.РФ откроет время не позднее чем за 10 дней до 22 мая, IRONSTAR — после обновления программ. [Отчёт](reviews/start-times-2026-12-22.md) |
| Расписание HARD TRAIL SWAMP и SAND (№54, 60) | Страниц этапов ещё нет, цены и дистанции взяты из положений ([#575](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/575)) |
| №19 Grand Kislovodsk, лимит 16,8 км | В положении 7 ч 40 мин, на странице 7,5 ч. Нужен ответ организатора |
| №98 Alol Ultra Trail, «Ночной 20К» | На странице 20 км, в календаре 21 км. Нужен ответ организатора ([#515](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/515)) |
| №134 «Золотая верста», 3 км | В программе 3 июля, в билете 4 июля. Нужен ответ организатора или новое положение |
| №179 «Южный слон», время | На площадке 05:00 у 9 км, 3 км и детского трейла: похоже на заглушку, на сайте не показывается. Нужна программа организатора |
| №336 «Осенний гром», 21 км | Цена: таблицы организатора расходятся. Тип трассы у №335 и №336 организатор не назвал |
| Даты Nikola-Lenivets Winter Wild Trail и «Дигории» | Агрегаторы называют другие даты. Нужно подтверждение организатора |
| №265–270 Open Band | Подробности этапов 2027 года; у №266 «Мгла» ещё нет места |
| Цены и регистрация ещё 33 стартов | Открытие продажи. У остальных пробелов нужны точные тарифы или утверждённая привязка дистанций, включая 0 ₽ у №140 ([#479](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/479)) |
| №260 и №261 ZELRUN | Содержание на официальном сайте. Владелец решил пока оставить без описания |
| №182 и №215 CITY RUN | Подтверждение даты. Силино: на площадке 27 марта, в тексте организатора 18 апреля. Измайлово: 5 и 7 августа |

## Сделано

| Дата | Что сделано | Кто | PR |
|---|---|---|---|
| 26.12 | Проверены все 24 старта 1–10 января: точное место у 15, время в Волгограде и Нефтекамске, срок регистрации в Лужниках, семь новых дистанций. Отмен и переносов нет. [Отчёт](reviews/january-starts-2026-12-26.md) | Claude | [#627](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/627), [#628](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/628), [#630](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/630) |
| 26.12 | Один сигнал на недоступный сайт, без повторов. Все 27 прежних сигналов закрылись сами | Claude | [#626](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/626) |
| 26.12 | Лимиты Grand Kislovodsk (№19), Nikola-Lenivets (№7) и Aurora Trail (№92) — на сайте | Claude | [#602](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/602), [#624](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/624) |
| 25.12 | «Бештаугорский Крест — зимний» (№4): новое положение, точка и место старта. Длина 16,5 км — по странице организатора, на площадке 17 | Claude | [#606](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/606), [#608](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/608) |
| 25.12 | «Хоббитский полумарафон» (№230): набор высоты 603 и 298 м. Царскосельский марафон (№23): действующая ссылка на положение | Claude | [#606](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/606), [#607](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/607) |
| 25.12 | Набор высоты: две партии, 50 значений. Массовый обход прекращён: возвращаться, когда выходят новые положения и страницы дистанций | Claude | [#593](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/593), [#601](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/601) |
| 25.12 | Лимит времени: из положений и из программ на карточках RussiaRunning. Сборщик читает программы сам; если программа спорит с известным лимитом, ничего не берёт | Claude | [#593](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/593), [#595](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/595), [#597](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/597), [#598](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/598), [#601](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/601), [#603](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/603) |
| 25.12 | Рождественский полумарафон в Омске (№3): новое положение, старты 13:00, 13:15 и 13:25, лимит полумарафона 3 часа | Claude | [#594](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/594), [#596](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/596) |
| 25.12 | Справка в сводке дня, если у старта ближайших 30 дней заменили положение | Claude | [#599](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/599) |
| 25.12 | Новогодний забег в Краснодаре (№331): сверена новая редакция положения, уточнено место | Claude | [#600](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/600) |
| 25.12 | Даты Казанского марафона, «Вышний Волочёк Race» и Московского полумарафона (17–18 апреля) остаются как есть | Владелец | [#591](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/591), [#592](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/592), [#604](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/604) |
| 24.12 | Winter Altai (№66), 42 и 21 км: 10:00 по странице «Расписание» организатора, решение владельца | Claude | [#578](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/578) |
| 24.12 | Серия HARD TRAIL (№20, 30, 54, 60, 63): дистанции, цены и сроки заявок; время у MUD, ROCK и NIGHT — из предварительного расписания, владелец согласился | Claude | [#573](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/573), [#575](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/575) |
| 24.12 | Новогодний забег в Краснодаре (№331): добавлен забег 2,027 км в 11:00, 10 км — в 11:30 вместо 09:00, лимит 2 часа. Время из предварительной программы, владелец согласился. Северную ходьбу не добавляли | Claude | [#568](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/568), [#569](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/569) |
| 24.12 | ЗаБег.РФ в Липецке (№308): время трёх детских стартов и ПСБ 5 км — по положению | Claude | [#567](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/567), [#570](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/570) |
| 24.12 | Волгоград Марафон: дата остаётся 10 мая, 9 мая — только выставка и выдача стартовых пакетов | Владелец | [#571](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/571) |
| 24.12 | Новая дистанция из положения остаётся вопросом очереди, внесённые длины закрывают вопрос о составе | Claude | [#565](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/565) |
| 24.12 | Новые дистанции: 3 км в Тюмени (№306), 1 км от 15 лет в Липецке (№308), 1,3 км в Ставрополе (№328). Точные длины ROSA RUN (№150): 28,2, 16,3, 9,51 и 6,89 км | Claude | [#546](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/546), [#564](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/564) |
| 24.12 | Подключена площадка grom.place: новые забеги находятся сами. Добавлены «Весенний гром» (№335) и «Осенний гром» (№336) | Claude | [#545](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/545), [#563](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/563) |
| 24.12 | Подтверждено: автообновление, собранное после полуночи по Москве, проходит проверку и сливается само | Автообновление | [#558](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/558) |
| 23.12 | HARD RUN (№333): время и лимиты по положению, забег 3 км. Северную ходьбу владелец решил не добавлять | Claude | [#538](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/538), [#544](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/544), [#548](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/548) |
| 23.12 | Fury Trail (№122): короткая дистанция 6 км вместо 5, по положению | Claude | [#547](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/547), [#549](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/549) |
| 23.12 | Вопросы о дистанциях «Джейраха» (№300), БСТ (№294), «Пулково — Пушкин» (№291) и Владимира (№329) закрыты: состав в календаре верный | Claude | [#546](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/546) |
| 23.12 | Ночное время детского старта на сайт не попадает и становится вопросом; убраны неверные часы у №179 и №333 | Claude | [#535](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/535), [#536](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/536) |
| 23.12 | Сбор и решения владельца, начатые до полуночи по Москве, после неё не отклоняются | Claude | [#534](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/534), [#539](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/539) |
| 23.12 | Проверка автообновлений с 00:00 до 03:00 по Москве больше не считает свежие данные вчерашними | Claude | [#532](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/532) |
| 23.12 | Срок окончания регистрации есть у 124 стартов вместо 26: все найденные на RussiaRunning пришли | Автообновление | [#510](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/510) |
| 23.12 | Сигналы #487 и #497 закрылись: «Джейрах» и Get.run снова читаются | Автообновление | [#500](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/500) |
| 22.12 | Прогон сборщика не падает, если во время него слили PR. Время и дни №98, время 81 и 100 км у №66 | Claude | [#515](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/515) |
| 22.12 | Разобрано время старта на сайтах кроме RussiaRunning ([отчёт](reviews/start-times-2026-12-22.md)). Подключены IRONSTAR (№151–153, 180, 181) и положение №149; у большинства остальных время ещё не опубликовано | Claude | [#514](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/514) |
| 22.12 | Срок окончания регистрации читается с RussiaRunning и обновляется сам. Внесённые вручную сроки не затираются | Claude | [#510](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/510) |
| 22.12 | MyRace: прямое объявление «Регистрация закрыта» важнее кнопки записи. «Забег перемен» (№140) на сайте закрыт | Claude | [#509](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/509) |
| 22.12 | Январские старты: описание №290, цены №275, время №172 и №114. Поиск ориентиров работает и в Крыму | Claude | [#508](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/508) |
| 22.12 | Расхождение времени старта до 30 минут — не вопрос, берётся раннее. Точное расписание из положения общим временем площадки не заменяется. Вопросы №3 и №8 закрыты | Claude | [#507](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/507) |
| 22.12 | Точки на карте есть у всех стартов: 32 нашёл автоматический поиск, 5 добавлены отдельно | Автообновление, Claude | [#506](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/506), [#508](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/508) |
| 22.12 | ЗаБег.РФ: в календаре все 33 города. Описания 10 городов, тип трассы, время в Ялте, Петрозаводске, Волгограде, Ставрополе и Воронеже | Claude | [#504](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/504), [#505](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/505) |
| 22.12 | Вкладка «Статистика»: топ-10 по «Хочу» или покупке | Claude | [#503](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/503) |
| 22.12 | Сборщик не теряет новые старты между прогонами, повторяет чтение GitHub после сбоя и задаёт меньше ложных вопросов | Claude | [#502](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/502) |
| 22.12 | Фильтр «Хотят наши атлеты» показывает и купленные слоты | Claude | [#501](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/501) |
| 22.12 | Каталог Get.run и анонс «Джейраха» снова читаются | Claude | [#500](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/500) |
| 21.12 | Сервер отметок сверяет номера по компактному каталогу и после 480 стартов. Скрипт Google обновлён | Claude | [#495](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/495) |
| 21.12 | Проверено на сайте: пришли цены и регистрация 55 стартов из [отчёта](reviews/price-coverage-2026-12-21.md) | Автообновление, Claude | [#479](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/479) |
| 21.12 | Ориентиры на карте ищутся строже: только объект с тем же названием (населённый пункт, парк, сквер, остров, мемориал, природный объект), без улиц, остановок, аэродромов и центров районов. PR с новыми точками сливается сам, если объекты OSM подтверждаются заново | Claude | [#492](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/492) |
| 21.12 | Точки по объектам OSM вручную: Муромский трейл, Дигория, «Пулково — Пушкин», Бабушкинский и Покровское-Стрешнево марафоны; Южнопортовый — центр района (сквера в OSM нет) | Claude | [#492](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/492), [#493](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/493) |
| 21.12 | README: подписи и возможности как на сайте | Claude | [#486](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/486) |
| 21.12 | Разобраны пробелы цен и регистрации у 55 стартов ([отчёт](reviews/price-coverage-2026-12-21.md)). Сборщик читает цены Ростовской сотки, Аргамак Трейла, Aurora Trail и Volyn Ultra, места Рождественского полумарафона и открытую запись Медового забега | Исполнитель | [#479](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/479)–[#485](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/485), [#491](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/491) |
| 20.12 | Тесты больше не падают около полуночи по Москве | Claude | [#478](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/478) |
| 20.12 | Время старта читается из программы на странице площадки или организатора (11 сайтов): 28 дистанций в 9 стартах. Только пустые значения, предварительное время не берётся | Claude | [#476](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/476) |
| 20.12 | Подробности карточек грузятся отдельным файлом сразу после списка: первый файл 159 → 117 КБ, список появляется раньше | Claude | [#475](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/475) |
| 20.12 | Проверка размера скрипта считает код отдельно от данных о стартах и не мешает росту календаря | Claude | [#473](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/473) |
| 20.12 | Города ЗаБег.РФ из официального списка серии добавляются автообновлением | Claude | [#471](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/471) |
| 20.12 | 12 стартов из разбора находок: Красноярск (№289), Муром (№290), «Пулково — Пушкин» (№291), Volyn Ultra (№292), Зимний Таганай, БСТ, Георгиевский полумарафон, Blizko Trail, «Северная дорога в Лавру», Дигория, Угреша-трейл, «Джейрах» (№293–300) | Claude | [#463](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/463), [#467](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/467), [#469](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/469), [#466](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/466), [#470](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/470) |
| 20.12 | Новый порядок этого файла: рабочие PR его не меняют, в описании PR — раздел «Для TASKS.md» | Claude | [#468](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/468) |
| 20.12 | Перепроверены шесть карточек без описания. Добавлены тексты у №129, №178 и №266. У №136, №251 и №282 ждём фактов о старте | Исполнитель | [#465](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/465) |
| 20.12 | Перепроверены причины пробелов у 29 стартов. Сняты 8 устаревших записей, у 21 сверены причины с источниками | Исполнитель | [#464](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/464) |
| 20.12 | Выбор организатора в фильтрах работает на iPhone: список строк вместо системного поля. На настоящем айфоне не проверено | Claude | [#462](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/462) |
| 20.12 | Перечитаны карточки и восстановлена сверка профилей RussiaRunning у №155, 157 и 158 по #419–421 | Исполнитель | [#461](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/461) |
| 20.12 | Сборщик читает набор высоты с площадок регистрации и заполняет пустые значения; новые старты приходят сразу с набором | Claude | [#459](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/459) |
| 20.12 | Разобраны 325 найденных, но не добавленных забегов: [отчёт](reviews/found-races-triage-2026-12-20.md) | Claude | [#458](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/458) |
| 20.12 | «Майская гроза» (№16): время по положению — 10 км в 10:00, 5 км в 10:10. На сайте его меняет автообновление после слияния | Claude | [#457](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/457) |
| 20.12 | Общий список задач — этот файл | Claude | [#456](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/456) |
| 20.12 | Описания 20 стартов без текста и обрезанная подпись детского забега в Волгограде | Claude | [#455](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/455) |
| 20.12 | Время детских стартов берётся из сверенного положения. На сайте исправлены детские забеги в Крыму (№111) и Волгограде (№281) | Claude | [#452](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/452), [#454](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/454) |
| 20.12 | Принимаются положения до 10 МБ и сверенные файлы с двумя годами в тексте. Исправлено время 10 км Сириуса (№9) и «Пепина Шафранного» (№120) | Claude | [#453](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/453), [#454](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/454) |
| 20.12 | Разобрана очередь: из 28 вопросов осталось 2 (№122 и №134). Исправлено время Челябинска и Волгограда, добавлены 4 дистанции у №253, №263 и №281 | Claude | [#449](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/449), [#451](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/451) |
| 20.12 | Цены Ростовского полумарафона-гандикапа (№178) | Исполнитель | [#447](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/447), [#448](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/448) |
| 20.12 | ЗаБег.РФ в Зеленоградске (№28): четыре дистанции и цены | Исполнитель | [#440](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/440), [#442](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/442), [#446](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/446) |
| 19.12 | Общие отметки команды обновляются сами и повторяют отправку после сбоя | Claude | [#443](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/443) |
| 19.12 | Заявка участника принимает дату в разных форматах | Claude | [#441](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/441) |
| 19.12 | Проверка PR и сверка не обрываются на медленных сайтах | Claude | [#439](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/439), [#444](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/444) |
| 19.12 | Описания 11 новых стартов. [Задача](reviews/new-race-descriptions-task-2026-12-19.md): остались регулярные описания новых стартов | Исполнитель | [#437](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/437) |
| 19.12 | Марафон в песках (№288) — по заявке участника | Claude | [#436](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/436), [#438](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/438) |
| 18.12 | Вкладка «Статистика» в таблице команды | Claude | [#424](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/424) |
| 18.12 | Цены и регистрация у стартов, которые сборщик не читал. [Задача](reviews/price-coverage-task-2026-12-18.md), [итог](reviews/price-coverage-2026-12-18.md) | Исполнитель | [#380](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/380), [#382](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/382)–[#387](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/387), [#389](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/389), [#390](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/390), [#411](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/411)–[#413](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/413), [#415](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/415), [#417](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/417), [#418](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/418), [#423](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/423), [#425](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/425), [#427](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/427) |
| 18.12 | Новые старты с reg.place добавляются сами, у карточек агрегатора прямая ссылка на регистрацию | Claude | [#393](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/393), [#394](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/394), [#410](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/410), [#414](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/414) |
| 18.12 | Семь трейлов Open Band (№264–270) | Claude | [#388](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/388), [#391](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/391) |
| 17.12 | Старты ZELRUN | Copilot, Claude | [#364](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/364)–[#366](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/366), [#375](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/375), [#377](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/377) |
| 16.12 | Тревоги источников и расхождения времени. [Задача](reviews/source-alerts-task-2026-12-16.md), [проверка](reviews/source-alerts-schedule-2026-12-16.md) | Исполнитель | [#334](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/334)–[#336](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/336) |
| 16.12 | Summer Wild Fest (№257) и Пустынный марафон в Петре (№254) — по заявкам участников | Claude | [#327](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/327), [#328](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/328), [#340](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/340), [#341](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/341) |
| 16.12 | Название «Старты 2027» и новый README | Claude | [#337](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/337), [#342](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/342) |
| 14–15.12 | Описания российских и зарубежных стартов. [Задача](reviews/race-descriptions-task-2026-12-15.md) | Исполнитель | [#281](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/281)–[#285](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/285), [#287](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/287)–[#292](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/292), [#294](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/294)–[#297](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/297), [#305](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/305), [#306](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/306) |
| 14–15.12 | Единый состав карточки и еженедельный отчёт о пробелах. [Задача](reviews/card-completeness-task-2026-12-14.md) | Исполнитель | [#277](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/277)–[#279](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/279) |
| 14–15.12 | Сборщик: приоритет стартам команды, ориентиры на карте, тип покрытия, меньше ложных вопросов | Claude | [#270](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/270)–[#274](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/274), [#286](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/286), [#301](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/301), [#303](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/303), [#304](https://github.com/echernyshevskiy/zabegi-rossii-2027/pull/304) |
