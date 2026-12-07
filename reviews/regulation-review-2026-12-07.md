# Разбор очереди положений — 7 декабря 2026

Проверены 64 уникальные ссылки из первой очереди. Это проверка документов, а не подтверждение всех фактов календаря. Названия, даты, дистанции и цены календаря не изменялись.

## Исправленные причины ложных вопросов

- Эстафета по Садовому кольцу: год ФЗ 329-ФЗ больше не считается сезоном мероприятия.
- GRUT, Зимний вальс, Crazy Owl, Vottovaara: окно перед повторным названием обрезало слово «редакция», и дата редакции 2026 ошибочно смешивалась с сезоном 2027.
- Подтверждены формальные названия в документах: «Арена Полумарафон», Lake Ice Race, «Челябинского легкоатлетического марафона», «Снежные километры истории» (Novgorod ICE). Соответствия действуют по ID события.
- Altai Ultra-Trail: исключены проверенные пути соседних мероприятий /bkt/ и /waut/ из общего меню; новые домены и иные ссылки продолжают попадать в контроль.
- Кальдера: положение о членстве в клубе отделено от положения забега.
- Золотая Верста: пустая HTML-оболочка больше не называется PDF-сканом.
- Ссылки, исчезнувшие после успешного чтения страницы, не сохраняются как новые документы. Сбой страницы не закрывает нерешённый вопрос; сам факт изменения ссылок остаётся в очереди до решения редактора.

## Ссылки и реальные ограничения

- [Arkhyz: текущая страница события](https://wildtrail.ru/awt) ведёт на [положение 2027](https://wildtrail.ru/awt/statement). Добавлен отдельный источник документа. Старый /awt27/statement даёт 404; ссылка площадки не объявляется исправной автоматически.
- Белый трейл: текущий /uf/3f3/Reglament_Belyy_2027.pdf прочитан и соответствует сезону. /uf/15f/ возвращает 404. В рабочих данных уже используется /3f3/ — дополнительной замены не требуется.
- Ледокол: ссылка ведёт на «Электро Трейл 2026», поэтому принадлежность документа не подтверждается.
- Пома, Пермский марафон, Ромашка, Каменск Урбан Трейл, Карабаш: прочитанные документы содержат противоречивые сезоны; контроль оставлен строгим.
- Старые положения 2026/2025 не подтверждают события 2027 года. Для Золотого кольца живая сверка GitHub подтвердила шесть побайтно одинаковых пар; Мышкин и Рыбинск содержат разные документы и остаются на разборе. Контрольные суммы приведены ниже.
- Архив Норильского горного старта содержит семь документов; единственный документ автоматически не выбран.
- Первый старт: PDF действительно скан. Визуально проверены страницы 1–2: утверждение/титул 2026 и проведение 31 декабря 2026. Для новогоднего старта это не доказывает ошибку сезона календаря: нужна программа перехода через полночь. Автоматическое подтверждение/OCR не подменены ручным предположением.
- Ночной забег PushkinRun, Хехцир, DAGRUN и МАРИЙ ФОРЕСТ: оставлена необходимость уточнения идентичности, общие названия не добавлялись как безусловные синонимы.

## Воспроизводимость

16 реальных текстовых примеров находятся в `pilot/tests/fixtures/regulation-texts.json.gz`: URL, SHA-256 исходного файла, дата чтения, ожидаемый результат и исходный текст окна проверки. Включены как подтверждённые сезоны, так и настоящие противоречия/чужой старт. Сырые PDF и временные загрузки не включены в репозиторий. Ошибки чтения ниже описывают конкретную попытку, а не окончательный статус доступности сайта.

## Результат чтения ссылок

Попытки: {'read': 46, 'error': 18}.

| ID | Забег | Ссылка | Чтение | SHA-256 |
|---|---|---|---|---|
| 1 | Новогодний забег «Первый старт» | [Документ](https://newyear.sport.mos.ru/documents/polozhenie-pervyy-start-2027.pdf) | Прочитан | 2b99c20b5071f073e59bc990773a2c68019a27a35f14a2bf07f1efc569604f62 |
| 4 | Бештаугорский Крест — зимний | [Документ](https://reg.russiarunning.com/file/f30a74e1-2204-4c99-ac56-6b6f459ac6ae/19.10.2026%20%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D0%B5%20%D0%91%D0%9A%D0%97%2027%20.pdf/download) | The read operation timed out | — |
| 9 | Сириус Автодром | [Документ](https://reg.russiarunning.com/file/093f1b38-1cdc-4a8c-b6a1-0e4ee3fcc918/%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D0%B5_%D0%A1%D0%B8%D1%80%D0%B8%D1%83%D1%81%20%D0%90%D0%B2%D1%82%D0%BE%D0%B4%D1%80%D0%BE%D0%BC_2027.pdf/download) | <urlopen error _ssl.c:1064: The handshake operation timed out> | — |
| 12 | Петербургский полумарафон «Арена» | [Документ](https://reg.russiarunning.com/file/33377053-6c78-4ffa-b264-01181acbff50/%D0%A0%D0%B5%D0%B3%D0%BB%D0%B0%D0%BC%D0%B5%D0%BD%D1%82%20%D0%90%D1%80%D0%B5%D0%BD%D0%B0%20%D0%9F%D0%BE%D0%BB%D1%83%D0%BC%D0%B0%D1%80%D0%B0%D1%84%D0%BE%D0%BD%202027.pdf/download) | Прочитан | d5ee26c4db25ce28b52e18035f64baf8411ebd82428a39b541b06f93a089d8f8 |
| 18 | Тутаевский полумарафон «Май. Мир. Молодость» | [Документ](https://disk.yandex.ru/i/y14Q8NM7BaBmbA) | Прочитан | e4d93b54e692543edb3240d9d656574d0afa387c276eb0090105c3c7857442ea |
| 18 | Тутаевский полумарафон «Май. Мир. Молодость» | [Документ](https://reg.russiarunning.com/file/b01ec646-0ff6-4962-b1cf-9e13e0ea8115/%D0%9F%D1%80%D0%BE%D0%B5%D0%BA%D1%82%20%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D1%8F%20%D0%A2%D1%83%D1%82%D0%B0%D0%B5%D0%B2%20%D0%91%D0%97%D0%9A%202027.pdf/download) | The read operation timed out | — |
| 22 | Baskunchak Ultra Discovery | [Документ](https://goldenultra.ru/files/regulations/bud_regulation_27.pdf) | Прочитан | d74284c9243f2830554b480d6700808e2825cfa242603119aa52d35075c49120 |
| 24 | Эстафета по Садовому кольцу | [Документ](https://runc.run/uploads/page_section_card_files/30112026_GardenRing_2027_Regulations.pdf) | Прочитан | a56145a3c7fe49deb1fbb8101c6a9d987b6cd13a9f4208d540bc8f0e31398595 |
| 26 | Мышкинский полумарафон «По шести холмам» | [Документ](https://disk.yandex.ru/i/nKaYZ6G0J-LfRQ) | Прочитан | 593447fbef5f57231d9118c3ac585745b146eb68636fea011c030b8b88f941df |
| 26 | Мышкинский полумарафон «По шести холмам» | [Документ](https://reg.russiarunning.com/file/297a0634-25b3-4775-8534-ace8c56b73ab/%D0%9F%D1%80%D0%BE%D0%B5%D0%BA%D1%82%20%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D1%8F%20%D0%9C%D1%8B%D1%88%D0%BA%D0%B8%D0%BD%20%20%D0%91%D0%97%D0%9A%202027.pdf/download) | The read operation timed out | — |
| 27 | ЗаБег.РФ · Ижевск | [Документ](https://reg.russiarunning.com/file/9186af9f-eaab-4afc-bee1-a61a81b745b7/23_05_2026_g_Polozhenia_Zabeg_rf_1.docx/download) | The read operation timed out | — |
| 29 | Переславский марафон «Александровские вёрсты» | [Документ](https://disk.yandex.ru/i/fqj4pv05S5sXvQ) | Прочитан | 9e41621bf82c095962b0d3adeeebaa50c57021cf9d42080e8a8cd30d45b87bee |
| 29 | Переславский марафон «Александровские вёрсты» | [Документ](https://reg.russiarunning.com/file/a83f8a32-a451-4901-94d8-0152b68af72b/%D0%9F%D1%80%D0%BE%D0%B5%D0%BA%D1%82%20%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D1%8F%20%D0%9F%D0%B5%D1%80%D0%B5%D1%81%D0%BB%D0%B0%D0%B2%D0%BB%D1%8C-%D0%97%D0%B0%D0%BB%D0%B5%D1%81%D1%81%D0%BA%D0%B8%D0%B9%20%D0%91%D0%97%D0%9A%202027.pdf/download) | The read operation timed out | — |
| 32 | Полумарафон «Здорово, Кострома!» | [Документ](https://disk.yandex.ru/i/QckyyISDN63lGg) | Прочитан | 2efe0854b7183ff9164d2aec51865cb468059dcb8397a0ae8e10bc25fdf035d1 |
| 32 | Полумарафон «Здорово, Кострома!» | [Документ](https://reg.russiarunning.com/file/c37ab8b3-0a13-4ba1-b6ed-8e3ce847ee33/%D0%9F%D1%80%D0%BE%D0%B5%D0%BA%D1%82%20%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D1%8F%20%D0%9A%D0%BE%D1%81%D1%82%D1%80%D0%BE%D0%BC%D0%B0%20%D0%91%D0%97%D0%9A%202027.pdf/download) | The read operation timed out | — |
| 35 | Altai Ultra-Trail | [Документ](https://altai-trail.ru/aut/rules/) | Прочитан | b7ea7a4983fbf27bb06a42f8d09593f9f818bb8e7b0bcf77cb27c8c8438e73db |
| 35 | Altai Ultra-Trail | [Документ](https://altai-trail.ru/bkt/rules/) | Прочитан | 8a2362582f658c53b992b412bebc885c915bc856e4fae8c800a4b50e244f6d3d |
| 35 | Altai Ultra-Trail | [Документ](https://altai-trail.ru/waut/rules/) | Прочитан | e28422586ece2747e40e93bfdd2a007a724ea18bee3cc609c2030fc912835045 |
| 36 | Arkhyz Wild Trail | [Документ](https://wildtrail.ru/awt27/statement) | HTTP Error 404: Not Found | — |
| 39 | Угличский полумарафон «Волжский берег» | [Документ](https://disk.yandex.ru/i/qQLd1efQwftLkQ) | <urlopen error _ssl.c:1064: The handshake operation timed out> | — |
| 39 | Угличский полумарафон «Волжский берег» | [Документ](https://reg.russiarunning.com/file/380f0dcf-d787-4735-913b-55e104ac53e1/%D0%9F%D1%80%D0%BE%D0%B5%D0%BA%D1%82%20%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D1%8F%20%D0%A3%D0%B3%D0%BB%D0%B8%D1%87%20%D0%91%D0%97%D0%9A%202027.pdf/download) | The read operation timed out | — |
| 44 | Golden Ring Ultra Trail 100 | [Документ](https://goldenultra.ru/files/regulations/grut_regulation.pdf) | Прочитан | 29916e39d27d8a2160966ef20fc95cc7168a4a2d956c227097bd5937e3a9d676 |
| 47 | Riekkalansaari Ultra Trail | [Документ](https://myrace.info/static/99ec5e39-0c4f-4609-99f4-0b82eae8f08b.pdf) | <urlopen error _ssl.c:1064: The handshake operation timed out> | — |
| 49 | Рыбинский полумарафон «Великий хлебный путь» | [Документ](https://disk.yandex.ru/i/xgx0Pg3WFbnUsw) | Прочитан | 91180376040d44b985825d5f9322b6a3f868b59c2da244154cf4457bbdc50a5b |
| 49 | Рыбинский полумарафон «Великий хлебный путь» | [Документ](https://reg.russiarunning.com/file/d79219cc-ccc7-4f1f-8b4d-0dc4a8e62545/%D0%9F%D1%80%D0%BE%D0%B5%D0%BA%D1%82%20%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D1%8F%20%D0%A0%D1%8B%D0%B1%D0%B8%D0%BD%D1%81%D0%BA%20%D0%91%D0%97%D0%9A%202027.pdf/download) | The read operation timed out | — |
| 50 | Камчатка Кальдера Трейл | [Документ](https://calderatrail.com/statement) | Прочитан | 98200dae3846999e5fde3d366ac2001ca46b73f04d5213da78c4012df741cd7f |
| 50 | Камчатка Кальдера Трейл | [Документ](https://calderatrail.com/statement2) | Прочитан | 63454e7712f07052c9ef46d7c69260641872e9dbdcae09878a39883be5ddfb42 |
| 51 | Норильск. Горный старт | [Документ](https://disk.360.yandex.ru/d/CRSSNGkrMIqn2w) | Прочитан | a28a7989d1c374362b0c7f0847084ab1455c64c1269e5addc6c30421a110535c |
| 52 | Полумарафон «Ростов Великий» | [Документ](https://disk.yandex.ru/i/n62OCfe8auAX-A) | The read operation timed out | — |
| 52 | Полумарафон «Ростов Великий» | [Документ](https://reg.russiarunning.com/file/65024ba8-e0b3-4aa2-891d-e9be759a8540/%D0%9F%D1%80%D0%BE%D0%B5%D0%BA%D1%82%20%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D1%8F%20%D0%A0%D0%BE%D1%81%D1%82%D0%BE%D0%B2%20%D0%91%D0%97%D0%9A%202027.pdf/download) | The read operation timed out | — |
| 57 | Ярославский полумарафон «Золотое кольцо» | [Документ](https://disk.yandex.ru/i/Avw0v4ldpDgk5A) | Прочитан | ba7f73c442195ffc7845fc859379aadb54e907ead25f7f03ebb4b9a21faeaa59 |
| 57 | Ярославский полумарафон «Золотое кольцо» | [Документ](https://reg.russiarunning.com/file/0d8d9de8-c3d3-4662-98f8-0766c2a04712/%D0%9F%D1%80%D0%BE%D0%B5%D0%BA%D1%82%20%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D1%8F%20%D0%AF%D1%80%D0%BE%D1%81%D0%BB%D0%B0%D0%B2%D0%BB%D1%8C%20%D0%91%D0%97%D0%9A%202027.pdf/download) | The read operation timed out | — |
| 65 | Белый трейл | [Документ](https://taigatrail.run/upload/uf/3f3/Reglament_Belyy_2027.pdf) | Прочитан | 4a671e02024033bd7ddeb50a3048ef96c8c5452f847f15412ef10f14c56a4a48 |
| 65 | Белый трейл | [Документ](https://taigatrail.run/upload/uf/15f/Reglament_Belyy_2027.pdf) | HTTP Error 404: Not Found | — |
| 67 | Зимний вальс. Чаепитие в Коломне | [Документ](https://goldenultra.ru/files/regulations/zv_regulation_2027.pdf) | Прочитан | 559cd3b4a01dedb6bf9a722c1ba5465ffceb20e649b2a72f3040bd7abf12b30a |
| 68 | Кросс «Московский Дрифт» · весна | [Документ](https://goldenultra.ru/mdc/mdc_regulation_spring_2027.pdf) | Прочитан | 8c8c69056d37185dfb9cd9ff4146072d6699eb2907859f5554afafa56c553bee |
| 72 | Сумасшедшая Сова · CrazyOwl50 | [Документ](https://goldenultra.ru/files/regulations/owl27_regulation.pdf) | Прочитан | 0fe1ba5ee5a3bed43b8e2b86fe65749f03282b805b848516155f7fcf04c23953 |
| 75 | Ночной забег PushkinRun | [Документ](https://reg.russiarunning.com/file/b38c6d11-b757-43ef-9416-5279fa572ca7/%D0%A0%D0%B5%D0%B3%D0%BB%D0%B0%D0%BC%D0%B5%D0%BD%D1%82%20%D0%9D%D0%BE%D1%87%D0%BD%D0%BE%D0%B9%20%D0%B7%D0%B0%D0%B1%D0%B5%D0%B3%202027.pdf/download) | Прочитан | 640e47f697902d6f46f77bb9f73a38ba2df690053fe3a9a707f44b47daf07faf |
| 76 | Воттоваара Ультра · Vottovaara Mountain Race | [Документ](https://goldenultra.ru/files/regulations/vmr_regulation_27.pdf) | Прочитан | 73af2ac7b7e18d5e46f05c8443d2b2b7643a8fd0a6eb6d5774178a163849f80f |
| 86 | Lake Ice Race · Гонка по льду | [Документ](https://docs.google.com/document/d/14B1LuC9FMMmtubtg6TyJoKVE7TzYd6uv/edit?usp=sharing&ouid=116518675824500330081&rtpof=true&sd=true) | Прочитан | 1ca468c7f99808c0a74dc6b97872055093d2324db879f5fd334ff6c66f84279b |
| 96 | Хехцир Трейл · весна | [Документ](https://reg.russiarunning.com/file/6a2e19fa-1824-4b1d-a5dc-5e9bd0e973c1/%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D0%B5%20%D0%A5%D0%B5%D1%85%D1%86%D0%B8%D1%80%D0%A2%D1%80%D0%B5%D0%B9%D0%BB%2017%2004%202027%20%D1%80%D0%B5%D0%B4%D0%B0%D0%BA%D1%86%D0%B8%D1%8F%201.docx/download) | Прочитан | 545043ae687f8e695d18e3c1611382e23cd5c147de1816a0e33c621f9e1c486d |
| 107 | Челябинский марафон | [Документ](https://reg.russiarunning.com/file/6a53c27d-2cd0-4bf9-b231-778274a22b5b/%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D0%B5_%D0%A7%D0%B5%D0%BB%D1%8F%D0%B1%D0%B8%D0%BD%D1%81%D0%BA%D0%B8%D0%B9_%D0%BC%D0%B0%D1%80%D0%B0%D1%84%D0%BE%D0%BD%202027%20%D1%81.pdf/download) | Прочитан | db67e7a773ff5e20a07ba20039f28a4bf2eca624a5936bbd387bfba8d0d8fd85 |
| 113 | Зимний забег DAGRUN | [Документ](https://reg.russiarunning.com/file/04521a54-f906-4a6a-90e3-bfaba2cda388/%D0%97%D0%B8%D0%BC%D0%BD%D0%B8%D0%B9%20%D0%B7%D0%B0%D0%B1%D0%B5%D0%B3%202027%20%D0%BD%D0%BE%D0%B2%D0%BE%D0%B5%20%D1%81%20%D0%BF%D1%80%D0%B0%D0%B2%D0%BA%D0%B0%D0%BC%D0%B8%20%D0%BE%D1%82%20%D0%90%D0%BD%D0%BD%D1%8B.docx/download) | Прочитан | 6dbdc8fb5452e552d6f74b80e9a5c5bb55905f3d403fcf6e26fceceb69f1b42d |
| 114 | Сердце Горностая | [Документ](https://docs.google.com/document/d/1AlcW-58asyF8-k_ukV2wZPA8PIJs7MlU7PiORZDzAqo/edit?usp=drive_link) | Прочитан | e4cfeaa094a2c058f2f8c1f5e00a8c7b7799dbdf926358107a5d7b157abb82cb |
| 115 | Три вершины | [Документ](https://docs.google.com/document/d/1n17d3_T_ZK7e5L_6bxw-Go3U39ZtENxvi78sc7-59Ss/edit?usp=drive_link) | Прочитан | 49933e39e9920db1a85ad1830556cce7d2be68ebbd599268f1105543e6f4b6f4 |
| 116 | Novgorod ICE | [Документ](https://reg.russiarunning.com/file/3aec38fa-59da-4f10-a53c-7f097fa3d4ef/%D0%9F%D0%9E%D0%9B%D0%9E%D0%96%D0%95%D0%9D%D0%98%D0%95%20Novgorod%20ICE-2027.pdf/download) | Прочитан | 3d4b2320c7b6af5e29db00d23cf4a0420ea93ab5c926bd6faf6af3ed2109563c |
| 117 | Горячий лёд Енисея | [Документ](https://docs.google.com/document/d/1NJMOV9t5K1gFlpiC9DU8d2zxnj7ziiFwob_YJbh9wyo/edit?usp=drive_link) | Прочитан | dbea2672b953d777b02a4d49a37a9d670cccad61398a4f82bcb992c4aec3984e |
| 120 | PŌMA RUN CUP | [Документ](https://reg.russiarunning.com/file/8c18165a-1bdc-45ef-a000-e216dcd4203e/%D0%9F%D0%BE%D0%BB%D0%BE%D0%B6%D0%B5%D0%BD%D0%B8%D0%B5%20%D1%82%D1%80%D0%B5%D0%B8%CC%86%D0%BB%20%D0%9F%D0%9E%D0%9C%D0%90%20%D0%A0%D0%90%D0%9D%20%D0%9A%D0%90%D0%9F-%202027.pdf/download) | Прочитан | 8980d60e79be7f20811f6ebf040492b3da5ea8b25de45f4a0540223c094a8567 |
| 124 | Фестиваль скайраннинга «Югус» | [Документ](https://disk.yandex.ru/d/c5OkS33rQZUqNg) | Прочитан | c4423e07b9ba2a8bc4b1d3336a184601bc17de9db4fd59c4445d9fd28d7d098a |
| 125 | DEBUT Backyard Ultra | [Документ](https://docs.google.com/document/d/1zj49t7cdlPnnPcWeke_iv8UfpstpEaTgTVErMD8twLw/edit?usp=sharing) | Прочитан | 997c2c0eaa41e86f7cf7e67fc8f854cb0acab93191c9474646888c17d57b7a87 |
| 126 | Энгри Бёрдс Трейл | [Документ](https://docs.google.com/document/d/1er7C34SH61eOv2oQba26boLaAC8zLP4iBOaRJA4Go4Y/edit?usp=sharing) | Прочитан | 2c1ccc4365a82cbd1d4ece91b07d8e27ec414a3ffa79a7958b9a2b6ef8c4cb9b |
| 128 | Пермский марафон | [Документ](https://reg.russiarunning.com/file/5a423611-ce7f-4d96-aab2-52596194d239/%D0%A0%D0%95%D0%93%D0%9B%D0%90%D0%9C%D0%95%D0%9D%D0%A2%20%D0%9F%D0%95%D0%A0%D0%9C%D0%A1%D0%9A%D0%98%D0%99%20%D0%9C%D0%90%D0%A0%D0%90%D0%A4%D0%9E%D0%9D%202027.docx/download) | Прочитан | 41a82a963ab082748eb18a9d759aedad0a1cd75a76e3387872d0027cf50c27ad |
| 130 | Варада трейл | [Документ](https://docs.google.com/document/d/1CgLxjI1OJFUwuRnNc5h9b-uxsif175X9DILQl9GA6mo/edit?usp=sharing) | Прочитан | abc675a70c350648fb1730b1f45ac46d4574cb821e8d2f18af92d382d34b1cee |
| 131 | Кунтаг Ультра Трейл | [Документ](https://disk.yandex.ru/i/F09FSXaU-_0KGw) | The read operation timed out | — |
| 132 | Закатная миля | [Документ](https://disk.yandex.ru/d/DUy42CMU4POTag) | Прочитан | 1f3e4976aa4e0167f8a61112cce5ac7d82cafd1aafb350206eaa09413d74434f |
| 133 | Тагил ультра трейл | [Документ](https://vk.com/doc174899528_693758260?hash=HOf76FbrSRogHxIZw6IlQcqNp40UtTzJ3BZi3ckAEMo&api=1&no_preview=1) | Прочитан | 71d3eef195024ade3beac1ef24f6e4b8cad9dfe47d076f11fbd8b9b2b5e40199 |
| 134 | Золотая верста | [Документ](https://souz-svobod.ru/rules) | Прочитан | 02f819825bfbd7fe7ee8762bd54976ff55a288ab4b6cddf1ecda1fa6d81c28eb |
| 135 | SkyRunFest | [Документ](https://disk.yandex.ru/i/WHAO5vo5hao4yA) | The read operation timed out | — |
| 137 | Красноярские мосты | [Документ](https://красноярскиймарафон.рф/regulations) | Прочитан | 2bbd3c7b4f916b3733d7d1faa8679f1c43f0a9a091aad84c0d9be68d44ae2af6 |
| 138 | Ледокол трейл | [Документ](https://disk.yandex.ru/d/tyhFz_CYeonenQ) | Прочитан | d9bb4e40195bf2fa1b83a52c3f8703e9bcbd01d30c853f80b30c07054ed5686b |
| 144 | VII горный трейл «Ромашка» | [Документ](https://myrace.info/static/29830c89-d3d6-4d94-b46c-05b0009c7ac8.pdf) | Прочитан | afdf7f7d8398e46545e620b78fff81ee29df2f40112300b614fce4b3b9cabb03 |
| 145 | МАРИЙ ФОРЕСТ RUN | [Документ](https://myrace.info/static/10c4c477-211a-448e-b42e-6020aefd1810.pdf) | Прочитан | 19421e3b8517a7a5aa97d15d64f62c92e8bd90077c05c90def0a1aca6e67da05 |
| 149 | Каменск Урбан Трейл | [Документ](https://myrace.info/static/2eabaaa2-730b-4cac-aad5-d505b6d73649.pdf) | Прочитан | 8391484d898371550b6e453ec05bbc66695af18822177fe81e00162752753d5b |
| 104 | Марафон.Карабаш · шоссе | [Документ](https://docs.google.com/document/d/1_NTmjd6ccsjwkS-3RvCB0ZC7OKcKx_Lx/edit?usp=sharing&ouid=116518675824500330081&rtpof=true&sd=true) | Прочитан | 19bcbcbee825a8737246adbf0e23413529c1235e72bd64b7ccbd91acb1344bb5 |

## Уточнение после живого прогона GitHub

[Прогон 47903197920](https://github.com/echernyshevskiy/zabegi-rossii-2027/actions/runs/47903197920) успешно завершён: прочитано/проверено 110 документов; подтверждены название и сезон 78 документов; в журнале 42 вопроса вместо прежних 53. В отчёте статус partial из-за трёх HTTP 404 (Arkhyz /awt27/statement, Белый трейл /15f/, Кунтаг). Успех workflow не означает отсутствие ошибок источников.

На runner удалось прочитать обе копии документов Золотого кольца: у шести стартов SHA-256 совпадает побайтно; у Мышкина и Рыбинска отличаются и файл, и текст. Для шести одинаковых пар и исправления области сбора AUT внесены dismiss-решения по точным ревизиям очереди. Разные документы Мышкина/Рыбинска не закрыты как зеркала. Решения не подтверждают новые даты, цены или дистанции; изменение файлов/ссылок возвращает вопрос.

| ID | Старт | Общий SHA-256 двух копий |
|---|---|---|
| 18 | Тутаевский полумарафон «Май. Мир. Молодость» | e4d93b54e692543edb3240d9d656574d0afa387c276eb0090105c3c7857442ea |
| 29 | Переславский марафон «Александровские вёрсты» | 9e41621bf82c095962b0d3adeeebaa50c57021cf9d42080e8a8cd30d45b87bee |
| 32 | Полумарафон «Здорово, Кострома!» | 2efe0854b7183ff9164d2aec51865cb468059dcb8397a0ae8e10bc25fdf035d1 |
| 39 | Угличский полумарафон «Волжский берег» | 0639c17edf250efa1f8c9afc5b5b5caa210e4eecf6173c04efaf4ded0cfade94 |
| 52 | Полумарафон «Ростов Великий» | 03f8187631d58bf4075a2d04d37840a0d10bee31c2d259a27a9a9c8f3a142fca |
| 57 | Ярославский полумарафон «Золотое кольцо» | ba7f73c442195ffc7845fc859379aadb54e907ead25f7f03ebb4b9a21faeaa59 |

## Итоговая проверка и сохранение

[Заключительный прогон 47904262683](https://github.com/echernyshevskiy/zabegi-rossii-2027/actions/runs/47904262683) завершён успешно. Проверено 106 документов; 71 с подтверждёнными названием и сезоном. В журнале осталось 41 вопрос (было 53), в свежей очереди по положениям — 39 (было 51). Семь точных редакторских решений применились: шесть одинаковых пар PDF и область сбора AUT имеют статус resolved. Два вопроса журнала не вошли в свежую очередь из-за недоступности исходных страниц; они не считаются решёнными.

Данные источников partial: три постоянных HTTP 404 и три тайм-аута GoldenUltra (BUD, GRUT, Московский дрифт). Это не ошибка всего workflow. Число подтверждённых документов меняется с доступностью сайтов; 78 — результат первой попытки, 71 — последней. Нельзя трактовать это как удаление старых подтверждений.

Проверено побайтное соответствие `documents.json` артефакта и опубликованной ветки `pilot/review-state`. Ни один ключ last_good из сохранённого до работы журнала не потерян. Даты, дистанции, цены, ID и пользовательские отметки календаря не менялись. Пройдено 165 тестов pilot и 14 тестов work.
