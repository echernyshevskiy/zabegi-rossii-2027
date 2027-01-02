# Рабочая очередь исполнителя

Здесь ещё нет готовых запросов владельцу. Исполнитель проверяет источники, сопоставляет дистанции и готовит конкретные правки. Этот список не запускает фоновую работу агентом.

| Забег / дистанция | Поле | Что разобрать | Сейчас | Наблюдения | ID |
| --- | --- | --- | --- | --- | --- |
| 1 этап Беговые гонки Сочи/Абхазия | Изменения дистанций и вариантов | Разбирается автоматикой; вопрос владельцу не требуется | Без изменений | Нет в календаре: 1 (все этапы) ([источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BegovyegonkiSochiAbkhaziya)) | 358:course_changes:inventory russiarunning commerce 358 s5 88f4745e2fae |
| Ночной забег в Планете | Изменения дистанций и вариантов | Разбирается автоматикой; вопрос владельцу не требуется | Без изменений | Нет в календаре: 1 (Забег Дедов морозов и снегурочек) ([источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=NochnoyzabegvPlanete)) | 359:course_changes:inventory russiarunning commerce 359 s5 a6ba3f5db4d3 |
| SUPER ЗАБЕГ — МУЗЫКАЛЬНАЯ СЕРИЯ | Изменения дистанций и вариантов | Разбирается автоматикой; вопрос владельцу не требуется | Без изменений | Нет в календаре: 1 (3 км (с 10 лет)) ([источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=SUPERMUZYKALNAYaSERIYa2026)) | 364:course_changes:inventory russiarunning commerce 364 s5 c5070cd04468 |
| Марьинская стрела | Даты забега | Разбирается автоматикой; вопрос владельцу не требуется | 2027-09-18 | 2027-04-11 ([источник](https://get.run/races/europe/russia/moskovskaya/moskva/zabeg-marinskaya-strela/)) | discovery:838f461c2fa673cec73e |
| Мама, Я Бегу! (Марьинская Стрела) | Изменения дистанций и вариантов | Разбирается автоматикой; вопрос владельцу не требуется | Без изменений | Нет в календаре: 2 (2 км (от 9 лет), 3 км (от 10 лет)) ([источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguMarinskayaStrela2027)) | 360:course_changes:inventory russiarunning commerce 360 s5 b33780eaa7bc |

## Зарубежные старты: на официальной странице изменилось

Сверенных строк нет в двух плановых прогонах подряд. Данные календаря не менялись: карточку нужно перепроверить. «Цена по расписанию» — новую цену сборщик не поставил.

| № | Старт | Что не найдено | Не найдено с |
| --- | --- | --- | --- |
| 229 | Килиманджаро марафон | [страница](https://www.kilimanjaromarathon.com/registration-race-info/race-info/) — регистрация: «Full Marathon(Sold Out) – 42.2km – 06h30» | 2026-12-31 |
| 264 | Open Band Трейлы «Буран» | [страница](https://reg.place/events/buran2027) — другая сверенная строка: «Дистанция 20,0 км Ограничения Возраст: c 1928 по 2011 г. р. От 4 736,84 ₽» и ещё 4; цена: «Дистанция 5,0 км Ограничения Возраст: c 1928 по 2015 г. р. От 3 684,21 ₽» | 2027-01-02 |
| 289 | Рождественский полумарафон в Красноярске | [страница](https://krasmarafon.ru/0701) — другая сверенная строка: «МЕСТ НЕТ» | 2026-12-29 |
| 296 | Blizko Trail | [страница](https://racetime.online/Blizko/blizko-27) — цена: «13K — 2100 ₽ 27K — 2400 ₽ 54K — 2800 ₽» | 2027-01-02 |
| 297 | Северная дорога в Лавру | [страница](https://racetime.online/Blizko/SDVL27) — цена: «160K — 6000 ₽ 120K — 5000 ₽ 60K — 5000 ₽ 30K — 4000 ₽» | 2026-12-30 |
| 299 | Угреша-трейл | [страница](https://racetime.online/Blizko/ugresha27) — цена: «7K — 1800 ₽ 15K — 2000 ₽ 30K — 2400 ₽ 60K — 2800 ₽» | 2027-01-02 |
| 349 | Валенсийский марафон | [страница](https://www.valenciaciudaddelrunning.com/en/marathon/reglamento-42k-valencia-2027/) — вместо страницы открывается другая: нет ни одной сверенной строки | 2027-01-02 |


# Не подтверждено перед автоматическим PR

Эти правки исключены из пакета. Остальные подтверждённые правки не блокируются.

| Старт / ID | Поле | Причина | Источник |
|---|---|---|---|
| Осенний Павловский забег / 3 | slot_start | Источники одного ранга расходятся: &quot;2027-10-03 10:40&quot; (programme-79, https://pushkin-run.ru/pavlovskautumn2027); &quot;2027-10-03 09:00&quot; (russiarunning-79, https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&amp;EventCode=OsenniyPavlovskiyzabeg2027); &quot;2027-10-03 09:00&quot; (russiarunning-commerce-79, https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&amp;EventCode=OsenniyPavlovskiyzabeg2027) | [programme-79](https://pushkin-run.ru/pavlovskautumn2027) · [russiarunning-79](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OsenniyPavlovskiyzabeg2027) · [russiarunning-commerce-79](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OsenniyPavlovskiyzabeg2027) |
| Осенний Павловский забег / 1 | slot_start | Источники одного ранга расходятся: &quot;2027-10-03 10:40&quot; (programme-79, https://pushkin-run.ru/pavlovskautumn2027); &quot;2027-10-03 09:00&quot; (russiarunning-79, https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&amp;EventCode=OsenniyPavlovskiyzabeg2027); &quot;2027-10-03 09:00&quot; (russiarunning-commerce-79, https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&amp;EventCode=OsenniyPavlovskiyzabeg2027) | [programme-79](https://pushkin-run.ru/pavlovskautumn2027) · [russiarunning-79](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OsenniyPavlovskiyzabeg2027) · [russiarunning-commerce-79](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OsenniyPavlovskiyzabeg2027) |
| Ультратрейл «Восьмёрка» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ultratrailvosmerka2027) |
| Ультратрейл «Тридцатка» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ULTRATREYLTRIDTsATKA2027) |
| Новогодний забег · Перовский сквер / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=NOVOGODNIYZABEG2027) |
| Новогодний забег · Перовский сквер / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=NOVOGODNIYZABEG2027) |
| Новогодний забег · Перовский сквер / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=NOVOGODNIYZABEG2027) |
| Девочки бегут / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=DEVOChKIBEGUT2027) |
| Девочки бегут / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=DEVOChKIBEGUT2027) |
| Девочки бегут / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=DEVOChKIBEGUT2027) |
| Девочки бегут / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=DEVOChKIBEGUT2027) |
| Девочки снова бегут / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=DEVOChKISNOVABEGUT2027) |
| Девочки снова бегут / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=DEVOChKISNOVABEGUT2027) |
| Девочки снова бегут / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=DEVOChKISNOVABEGUT2027) |
| Девочки снова бегут / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=DEVOChKISNOVABEGUT2027) |
| 125 районов-марафонов — Силино / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=SILINOMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Силино / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=SILINOMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Силино / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=SILINOMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Восточный / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=VOSTOChNYYMARAFON2027) |
| 125 районов-марафонов — Восточный / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=VOSTOChNYYMARAFON2027) |
| 125 районов-марафонов — Восточный / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=VOSTOChNYYMARAFON2027) |
| 125 районов-марафонов — Крюково / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KRYuKOVOMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Крюково / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KRYuKOVOMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Крюково / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KRYuKOVOMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Матушкино / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MATUShKINOMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Матушкино / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MATUShKINOMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Матушкино / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MATUShKINOMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Савёлки / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=SAVYoLKIMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Савёлки / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=SAVYoLKIMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Савёлки / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=SAVYoLKIMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Старое Крюково / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=STAROEKRYuKOVOMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Старое Крюково / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=STAROEKRYuKOVOMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Старое Крюково / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=STAROEKRYuKOVOMARAFONZELENOGRAD2027) |
| 125 районов-марафонов — Крылатское / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KRYLATSKOEMARAFON6zabeg) |
| 125 районов-марафонов — Крылатское / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KRYLATSKOEMARAFON6zabeg) |
| 125 районов-марафонов — Крылатское / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KRYLATSKOEMARAFON6zabeg) |
| 125 районов-марафонов — Аэропорт / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=AEROPORTMARAFON2zabeg) |
| 125 районов-марафонов — Аэропорт / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=AEROPORTMARAFON2zabeg) |
| 125 районов-марафонов — Аэропорт / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=AEROPORTMARAFON2zabeg) |
| 125 районов-марафонов — Филёвский парк / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=FILYoVSKIYPARKMARAFON) |
| 125 районов-марафонов — Филёвский парк / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=FILYoVSKIYPARKMARAFON) |
| 125 районов-марафонов — Филёвский парк / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=FILYoVSKIYPARKMARAFON) |
| 125 районов-марафонов — Алексеевский / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ALEKSEEVSKIYMARAFON2027) |
| 125 районов-марафонов — Алексеевский / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ALEKSEEVSKIYMARAFON2027) |
| 125 районов-марафонов — Алексеевский / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ALEKSEEVSKIYMARAFON2027) |
| 125 районов-марафонов — Южное Тушино / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOETUShINOMARAFON2027) |
| 125 районов-марафонов — Южное Тушино / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOETUShINOMARAFON2027) |
| 125 районов-марафонов — Южное Тушино / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOETUShINOMARAFON2027) |
| 125 районов-марафонов — Капотня / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOEMARAFON) |
| 125 районов-марафонов — Капотня / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOEMARAFON) |
| 125 районов-марафонов — Капотня / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOEMARAFON) |
| 125 районов-марафонов — Якиманка / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YaKIMANKAMARAFON) |
| 125 районов-марафонов — Якиманка / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YaKIMANKAMARAFON) |
| 125 районов-марафонов — Якиманка / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YaKIMANKAMARAFON) |
| 125 районов-марафонов — Раменки / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=RAMENKIMARAFON2027) |
| 125 районов-марафонов — Раменки / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=RAMENKIMARAFON2027) |
| 125 районов-марафонов — Раменки / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=RAMENKIMARAFON2027) |
| 125 районов-марафонов — Ярославский / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YaROSLAVSKIYMARAFON) |
| 125 районов-марафонов — Ярославский / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YaROSLAVSKIYMARAFON) |
| 125 районов-марафонов — Ярославский / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YaROSLAVSKIYMARAFON) |
| Фили-Давыдково марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=FILIDAVYDKOVOMARAFON) |
| Фили-Давыдково марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=FILIDAVYDKOVOMARAFON) |
| Фили-Давыдково марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=FILIDAVYDKOVOMARAFON) |
| Арбат марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ARBATSKIYMARAFON2027) |
| Арбат марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ARBATSKIYMARAFON2027) |
| Арбат марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ARBATSKIYMARAFON2027) |
| Алтуфьевский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ALTUFEVSKIYMARAFON2027) |
| Алтуфьевский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ALTUFEVSKIYMARAFON2027) |
| Алтуфьевский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ALTUFEVSKIYMARAFON2027) |
| Хамовники марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KhAMOVNIKIMARAFON) |
| Хамовники марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KhAMOVNIKIMARAFON) |
| Хамовники марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KhAMOVNIKIMARAFON) |
| Ховрино марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KhOVRINOMARAFON) |
| Ховрино марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KhOVRINOMARAFON) |
| Ховрино марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KhOVRINOMARAFON) |
| Хорошёво-Мнёвники марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KhOROShYoVOMNYoVNIKIMARAFON) |
| Хорошёво-Мнёвники марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KhOROShYoVOMNYoVNIKIMARAFON) |
| Хорошёво-Мнёвники марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KhOROShYoVOMNYoVNIKIMARAFON) |
| Бескудниковский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BESKUDNIKOVSKIYZABEG2026) |
| Бескудниковский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BESKUDNIKOVSKIYZABEG2026) |
| Бескудниковский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BESKUDNIKOVSKIYZABEG2026) |
| Хорошёвский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KhOROShYoVSKIYMARAFON) |
| Хорошёвский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KhOROShYoVSKIYMARAFON) |
| Хорошёвский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=KhOROShYoVSKIYMARAFON) |
| Басманный марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BASMANNYYMARAFON2027) |
| Басманный марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BASMANNYYMARAFON2027) |
| Басманный марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BASMANNYYMARAFON2027) |
| Царицыно марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TsARITsYNOMARAFON) |
| Царицыно марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TsARITsYNOMARAFON) |
| Царицыно марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TsARITsYNOMARAFON) |
| Беговой марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BEGOVOYMARAFON2027) |
| Беговой марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BEGOVOYMARAFON2027) |
| Беговой марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BEGOVOYMARAFON2027) |
| Черёмушки марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ChERYoMUShKIMARAFON) |
| Черёмушки марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ChERYoMUShKIMARAFON) |
| Черёмушки марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ChERYoMUShKIMARAFON) |
| Бибирево марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BIBIREVOMARAFON2027) |
| Бибирево марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BIBIREVOMARAFON2027) |
| Бибирево марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BIBIREVOMARAFON2027) |
| Чертаново Северное марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ChERTANOVOSEVERNOEMARAFON) |
| Чертаново Северное марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ChERTANOVOSEVERNOEMARAFON) |
| Чертаново Северное марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ChERTANOVOSEVERNOEMARAFON) |
| Братеево марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BRATEEVOMARAFON2027) |
| Братеево марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BRATEEVOMARAFON2027) |
| Братеево марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BRATEEVOMARAFON2027) |
| Чертаново Центральное марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ChERTANOVOTsENTRALNOEMARAFON) |
| Чертаново Центральное марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ChERTANOVOTsENTRALNOEMARAFON) |
| Чертаново Центральное марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ChERTANOVOTsENTRALNOEMARAFON) |
| Строгино марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MARINOMARAFON2027) |
| Строгино марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MARINOMARAFON2027) |
| Строгино марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MARINOMARAFON2027) |
| Чертаново Южное марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ChERTANOVOYuZhNOEMARAFON) |
| Чертаново Южное марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ChERTANOVOYuZhNOEMARAFON) |
| Чертаново Южное марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ChERTANOVOYuZhNOEMARAFON) |
| Измайлово марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=IZMAYLOVOMARAFON2027) |
| Измайлово марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=IZMAYLOVOMARAFON2027) |
| Измайлово марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=IZMAYLOVOMARAFON2027) |
| Щукино марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ShchUKINOMARAFON) |
| Щукино марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ShchUKINOMARAFON) |
| Щукино марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ShchUKINOMARAFON) |
| Метрогородок марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=METROGORODOKMARAFON2027) |
| Метрогородок марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=METROGORODOKMARAFON2027) |
| Метрогородок марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=METROGORODOKMARAFON2027) |
| Южное Медведково марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOEMEDVEDKOVOMARAFON) |
| Южное Медведково марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOEMEDVEDKOVOMARAFON) |
| Южное Медведково марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOEMEDVEDKOVOMARAFON) |
| Можайский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MOZhAYSKIYMARAFON2027) |
| Можайский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MOZhAYSKIYMARAFON2027) |
| Можайский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MOZhAYSKIYMARAFON2027) |
| Орехово-Борисово Южное марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOETUShINOMARAFON) |
| Орехово-Борисово Южное марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOETUShINOMARAFON) |
| Орехово-Борисово Южное марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOETUShINOMARAFON) |
| Бабушкинский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BABUShKINSKIYMARAFON2027) |
| Бабушкинский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BABUShKINSKIYMARAFON2027) |
| Бабушкинский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BABUShKINSKIYMARAFON2027) |
| Южное Бутово марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOEBUTOVOMARAFON) |
| Южное Бутово марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOEBUTOVOMARAFON) |
| Южное Бутово марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOEBUTOVOMARAFON) |
| Южнопортовый марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOPORTOVYYMARAFON) |
| Южнопортовый марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOPORTOVYYMARAFON) |
| Южнопортовый марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNOPORTOVYYMARAFON) |
| Академический марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=AKADEMIChESKIYMARAFON2zabeg) |
| Академический марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=AKADEMIChESKIYMARAFON2zabeg) |
| Академический марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=AKADEMIChESKIYMARAFON2zabeg) |
| Останкинский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OSTANKINSKIYMARAFON2027) |
| Останкинский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OSTANKINSKIYMARAFON2027) |
| Останкинский марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OSTANKINSKIYMARAFON2027) |
| Покровское-Стрешнево марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=POKROVSKOESTREShNEVOMARAFON2027) |
| Покровское-Стрешнево марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=POKROVSKOESTREShNEVOMARAFON2027) |
| Покровское-Стрешнево марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=POKROVSKOESTREShNEVOMARAFON2027) |
| Ясенево марафон — финал всей серии / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YaSENEVOMARAFON) |
| Ясенево марафон — финал всей серии / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YaSENEVOMARAFON) |
| Ясенево марафон — финал всей серии / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YaSENEVOMARAFON) |
| ЗаБег.РФ · Ялта / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegrfyalta27) |
| ЗаБег.РФ · Ялта / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegrfyalta27) |
| ЗаБег.РФ · Ялта / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegrfyalta27) |
| ЗаБег.РФ · Ялта / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegrfyalta27) |
| ЗаБег.РФ · Пермь / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegrfperm2027) |
| ЗаБег.РФ · Пермь / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegrfperm2027) |
| ЗаБег.РФ · Пермь / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegrfperm2027) |
| ЗаБег.РФ · Пермь / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegrfperm2027) |
| ЗаБег.РФ · Пермь / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegrfperm2027) |
| ЗаБег.РФ · Пермь / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegrfperm2027) |
| ЗаБег.РФ · Тюмень / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TyumenskiypolumarafonZaBegRF2027) |
| ЗаБег.РФ · Тюмень / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TyumenskiypolumarafonZaBegRF2027) |
| ЗаБег.РФ · Тюмень / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TyumenskiypolumarafonZaBegRF2027) |
| ЗаБег.РФ · Тюмень / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TyumenskiypolumarafonZaBegRF2027) |
| ЗаБег.РФ · Тюмень / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TyumenskiypolumarafonZaBegRF2027) |
| ЗаБег.РФ · Тюмень / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TyumenskiypolumarafonZaBegRF2027) |
| ЗаБег.РФ · Оренбург / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OrenburgHalfMarathonZaBegRF2027) |
| ЗаБег.РФ · Оренбург / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OrenburgHalfMarathonZaBegRF2027) |
| ЗаБег.РФ · Оренбург / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OrenburgHalfMarathonZaBegRF2027) |
| ЗаБег.РФ · Оренбург / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OrenburgHalfMarathonZaBegRF2027) |
| ЗаБег.РФ · Оренбург / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OrenburgHalfMarathonZaBegRF2027) |
| ЗаБег.РФ · Оренбург / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OrenburgHalfMarathonZaBegRF2027) |
| ЗаБег.РФ · Оренбург / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OrenburgHalfMarathonZaBegRF2027) |
| ЗаБег.РФ · Липецк / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=lipetsk2027) |
| ЗаБег.РФ · Липецк / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=lipetsk2027) |
| ЗаБег.РФ · Липецк / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=lipetsk2027) |
| ЗаБег.РФ · Петрозаводск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegptz2027) |
| ЗаБег.РФ · Петрозаводск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegptz2027) |
| ЗаБег.РФ · Петрозаводск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegptz2027) |
| ЗаБег.РФ · Петрозаводск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegptz2027) |
| ЗаБег.РФ · Петрозаводск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=zabegptz2027) |
| ЗаБег.РФ · Волгоград / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=VolgogradskiyPolumarafonZaBegRF22052027) |
| ЗаБег.РФ · Волгоград / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=VolgogradskiyPolumarafonZaBegRF22052027) |
| ЗаБег.РФ · Волгоград / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=VolgogradskiyPolumarafonZaBegRF22052027) |
| ЗаБег.РФ · Волгоград / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=VolgogradskiyPolumarafonZaBegRF22052027) |
| ЗаБег.РФ · Барнаул / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ZaBegRF2027) |
| ЗаБег.РФ · Барнаул / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ZaBegRF2027) |
| ЗаБег.РФ · Барнаул / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ZaBegRF2027) |
| ЗаБег.РФ · Барнаул / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ZaBegRF2027) |
| ЗаБег.РФ · Воронеж / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=VoronezhskiypolumarafonZaBegRF2027) |
| ЗаБег.РФ · Воронеж / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=VoronezhskiypolumarafonZaBegRF2027) |
| ЗаБег.РФ · Воронеж / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=VoronezhskiypolumarafonZaBegRF2027) |
| ЗаБег.РФ · Воронеж / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=VoronezhskiypolumarafonZaBegRF2027) |
| ЗаБег.РФ · Воронеж / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=VoronezhskiypolumarafonZaBegRF2027) |
| ЗаБег.РФ · Череповец / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ZaBeGRF22052027) |
| ЗаБег.РФ · Череповец / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ZaBeGRF22052027) |
| ЗаБег.РФ · Череповец / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ZaBeGRF22052027) |
| ЗаБег.РФ · Череповец / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ZaBeGRF22052027) |
| Мульти серия — Дисней — Тимон и Пумба / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MULTISERIYaDISNEYTIMONIPUMBA) |
| Мульти серия — Дисней — Тимон и Пумба / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MULTISERIYaDISNEYTIMONIPUMBA) |
| Мульти серия — Дисней — Тимон и Пумба / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MULTISERIYaDISNEYTIMONIPUMBA) |
| Мульти серия — Дисней — Тимон и Пумба / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MULTISERIYaDISNEYTIMONIPUMBA) |
| SUPER ЗАБЕГ — МУЗЫКАЛЬНАЯ СЕРИЯ / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=SUPERMUZYKALNAYaSERIYa2026) |
| SUPER ЗАБЕГ — МУЗЫКАЛЬНАЯ СЕРИЯ / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=SUPERMUZYKALNAYaSERIYa2026) |
| SUPER ЗАБЕГ — МУЗЫКАЛЬНАЯ СЕРИЯ / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=SUPERMUZYKALNAYaSERIYa2026) |
| SUPER ЗАБЕГ — МУЗЫКАЛЬНАЯ СЕРИЯ / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=SUPERMUZYKALNAYaSERIYa2026) |
| SUPER ЗАБЕГ — МУЗЫКАЛЬНАЯ СЕРИЯ / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=SUPERMUZYKALNAYaSERIYa2026) |
| Novgorod ICE / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/file/3aec38fa-59da-4f10-a53c-7f097fa3d4ef/%D0%9F%D0%9E%D0%9B%D0%9E%D0%96%D0%95%D0%9D%D0%98%D0%95%20Novgorod%20ICE-2027.pdf/download) |
| БСТ Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BSTUltraTreyl2027) |
| БСТ Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BSTUltraTreyl2027) |
| БСТ Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BSTUltraTreyl2027) |
| БСТ Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BSTUltraTreyl2027) |
| Колывань трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Kolyvantreyl2027) |
| Пельменный кубок · 1 этап / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=PelmenGlazov) |
| Пельменный кубок · 1 этап / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=PelmenGlazov) |
| Пельменный кубок · 1 этап / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=PelmenGlazov) |
| Новогодний забег · Нефтекамск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=0301) |
| Новогодний забег · Нефтекамск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=0301) |
| Пельменный кубок · 2 этап / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=PelmenVotkinsk) |
| Пельменный кубок · 2 этап / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=PelmenVotkinsk) |
| Пельменный кубок · 2 этап / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=PelmenVotkinsk) |
| Пельменный кубок · 3 этап / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=PelmenIzhevsk) |
| Пельменный кубок · 3 этап / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=PelmenIzhevsk) |
| Пельменный кубок · 3 этап / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=PelmenIzhevsk) |
| Пельменный кубок · 3 этап / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=PelmenIzhevsk) |
| О-трейл «Эстафета поколений» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OtreylESTAFETAPOKOLENIY2027) |
| О-трейл «Эстафета поколений» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OtreylESTAFETAPOKOLENIY2027) |
| Арктический марафон · Архангельск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=IVAKTIChESKIYZABEG) |
| Арктический марафон · Архангельск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=IVAKTIChESKIYZABEG) |
| Арктический марафон · Архангельск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=IVAKTIChESKIYZABEG) |
| Арктический марафон · Архангельск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=IVAKTIChESKIYZABEG) |
| Арктический марафон · Архангельск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=IVAKTIChESKIYZABEG) |
| Арктический марафон · Архангельск / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=IVAKTIChESKIYZABEG) |
| Трейлфест «Южный слон» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNYYSLONFEST) |
| Трейлфест «Южный слон» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNYYSLONFEST) |
| Трейлфест «Южный слон» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNYYSLONFEST) |
| Трейлфест «Южный слон» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNYYSLONFEST) |
| Трейлфест «Южный слон» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNYYSLONFEST) |
| Трейлфест «Южный слон» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=YuZhNYYSLONFEST) |
| Бегущий Нальчик / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BegushchiyNalchik16052027) |
| Бегущий Нальчик / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BegushchiyNalchik16052027) |
| Бегущий Нальчик / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BegushchiyNalchik16052027) |
| Бегущий Нальчик / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BegushchiyNalchik16052027) |
| Трейлфест Минводы / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TreylfestMinvody2027) |
| Трейлфест Минводы / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TreylfestMinvody2027) |
| Трейлфест Минводы / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TreylfestMinvody2027) |
| Трейлфест Минводы / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=TreylfestMinvody2027) |
| Исеть Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=isetultratrail2027) |
| Исеть Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=isetultratrail2027) |
| Исеть Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=isetultratrail2027) |
| Исеть Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=isetultratrail2027) |
| Исеть Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=isetultratrail2027) |
| Исеть Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=isetultratrail2027) |
| Исеть Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=isetultratrail2027) |
| X юбилейный полумарафон «Бегущая Вологда» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=XyubileynyypolumarafonBegushchayaVologda) |
| X юбилейный полумарафон «Бегущая Вологда» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=XyubileynyypolumarafonBegushchayaVologda) |
| X юбилейный полумарафон «Бегущая Вологда» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=XyubileynyypolumarafonBegushchayaVologda) |
| X юбилейный полумарафон «Бегущая Вологда» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=XyubileynyypolumarafonBegushchayaVologda) |
| X юбилейный полумарафон «Бегущая Вологда» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=XyubileynyypolumarafonBegushchayaVologda) |
| X юбилейный полумарафон «Бегущая Вологда» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=XyubileynyypolumarafonBegushchayaVologda) |
| Чарыш трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Charyshtreyl2027) |
| Чарыш трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Charyshtreyl2027) |
| Чарыш трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Charyshtreyl2027) |
| Чарыш трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Charyshtreyl2027) |
| Чарыш трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Charyshtreyl2027) |
| Мама, Я Бегу! (Осенний забег) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguOsenniyzabeg2027) |
| Мама, Я Бегу! (Осенний забег) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguOsenniyzabeg2027) |
| Мама, Я Бегу! (Осенний забег) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguOsenniyzabeg2027) |
| Мама, Я Бегу! (Осенний забег) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguOsenniyzabeg2027) |
| Мама, Я Бегу! (Осенний забег) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguOsenniyzabeg2027) |
| Мама, Я Бегу! (Осенний забег) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguOsenniyzabeg2027) |
| Десятый Кубок бегового клуба «ChelRunners» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=DesyatyyKubokbegovogoklubaChelRunners) |
| Десятый Кубок бегового клуба «ChelRunners» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=DesyatyyKubokbegovogoklubaChelRunners) |
| Десятый Кубок бегового клуба «ChelRunners» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=DesyatyyKubokbegovogoklubaChelRunners) |
| Симферопольский полумарафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Simferopolskiypolumarafon2027) |
| Симферопольский полумарафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Simferopolskiypolumarafon2027) |
| Симферопольский полумарафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Simferopolskiypolumarafon2027) |
| 38 Волгоград марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=38VOLGOGRADMARAFON2027) |
| 38 Волгоград марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=38VOLGOGRADMARAFON2027) |
| 38 Волгоград марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=38VOLGOGRADMARAFON2027) |
| 38 Волгоград марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=38VOLGOGRADMARAFON2027) |
| 38 Волгоград марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=38VOLGOGRADMARAFON2027) |
| 38 Волгоград марафон / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=38VOLGOGRADMARAFON2027) |
| Солонешное трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Soloneshnoetreyl2027) |
| Солонешное трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Soloneshnoetreyl2027) |
| Солонешное трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Soloneshnoetreyl2027) |
| Солонешное трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Soloneshnoetreyl2027) |
| Солонешное трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Soloneshnoetreyl2027) |
| Дигория Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OTreylDigoriya2027) |
| Дигория Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OTreylDigoriya2027) |
| Дигория Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OTreylDigoriya2027) |
| Дигория Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OTreylDigoriya2027) |
| Дигория Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OTreylDigoriya2027) |
| Дигория Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OTreylDigoriya2027) |
| Дигория Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OTreylDigoriya2027) |
| Дигория Ультра Трейл / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=OTreylDigoriya2027) |
| Марафон «Джейрах» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=djeirah2027) |
| Марафон «Джейрах» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=djeirah2027) |
| Марафон «Джейрах» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=djeirah2027) |
| Марафон «Джейрах» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=djeirah2027) |
| Марафон «Джейрах» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=djeirah2027) |
| Марафон «Джейрах» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=djeirah2027) |
| Марафон «Джейрах» / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=djeirah2027) |
| Рождественский забег 07.01. / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ROZhDESTVENSKIYZABEG202707012026) |
| HARD RUN / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=HARDRUN2027) |
| HARD RUN / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=HARDRUN2027) |
| HARD RUN / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=HARDRUN2027) |
| HARD RUN / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=HARDRUN2027) |
| HARD RUN / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=HARDRUN2027) |
| Забег БЕЛЫХ ПОМПОНОВ / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ZabegBELYKhPOMPONOV2027) |
| Забег БЕЛЫХ ПОМПОНОВ / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ZabegBELYKhPOMPONOV2027) |
| Забег БЕЛЫХ ПОМПОНОВ / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ZabegBELYKhPOMPONOV2027) |
| Забег БЕЛЫХ ПОМПОНОВ / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ZabegBELYKhPOMPONOV2027) |
| 1 этап Беговые гонки Сочи/Абхазия / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BegovyegonkiSochiAbkhaziya) |
| 1 этап Беговые гонки Сочи/Абхазия / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=BegovyegonkiSochiAbkhaziya) |
| Ночной забег в Планете / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=NochnoyzabegvPlanete) |
| Ночной забег в Планете / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=NochnoyzabegvPlanete) |
| Ночной забег в Планете / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=NochnoyzabegvPlanete) |
| Ночной забег в Планете / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=NochnoyzabegvPlanete) |
| Ночной забег в Планете / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=NochnoyzabegvPlanete) |
| Мама, Я Бегу! (Марьинская Стрела) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguMarinskayaStrela2027) |
| Мама, Я Бегу! (Марьинская Стрела) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguMarinskayaStrela2027) |
| Мама, Я Бегу! (Марьинская Стрела) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguMarinskayaStrela2027) |
| Мама, Я Бегу! (Марьинская Стрела) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguMarinskayaStrela2027) |
| Мама, Я Бегу! (Марьинская Стрела) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguMarinskayaStrela2027) |
| Мама, Я Бегу! (Марьинская Стрела) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguMarinskayaStrela2027) |
| Мама, Я Бегу! (Марьинская Стрела) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguMarinskayaStrela2027) |
| Мама, Я Бегу! (Марьинская Стрела) / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=MamaYaBeguMarinskayaStrela2027) |
| 3 этап Беговые гонки Сочи/Абхазия / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=3etapBegovyegonkiSochiAbkhaziya) |
| 5 этап Беговые гонки Сочи/Абхазия / event | slot_start | Нет однозначного источника | [источник](https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=5etapBegovyegonkiSochiAbkhaziya) |
