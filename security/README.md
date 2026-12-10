# Проверки безопасности CI

`Security checks` вызывается каждым PR в main из обычной сборки, включая PR
приложения. После слияния он также работает на push в main, по понедельникам
в 03:25 UTC (06:25 МСК) и вручную. Все задания имеют только `contents: read`;
сохранение Git credentials отключено. Токены приложения и рабочая таблица не нужны.

## Что блокирует PR

Обязательное имя `build-and-test` сохранено. Оно зависит от задания безопасности,
запускается с `if: always()` и первым шагом требует результат `success`.
Ошибка, пропуск или отмена проверки не превращаются в зелёную сборку.
Три обязательных результата данных и их публикация не изменены.

- Все внешние Actions закреплены на полных SHA официальных репозиториев.
  `check_action_pins.py` разбирает YAML и отклоняет плавающие ссылки, в том числе
  записанные строкой с кавычками или переносом. Dependabot раз в неделю предлагает
  обновления Actions и Python отдельными PR. Автослияние не включается.
- Gitleaks 8.30.1 проверяет полный отслеживаемый снимок и все коммиты PR от base
  до head. Файл, удалённый следующим коммитом, остаётся в области проверки.
  Старую историю main это не объявляет очищенной: alert о старом стороннем ключе
  рассматривается отдельно. Логи содержат только количества, отчёты с совпадениями
  не публикуются. Для локального разбора запускайте Gitleaks с `--redact=100`.
- `.gitleaks.toml` сохраняет стандартные правила. Единственное исключение относится
  к точным сравнениям `source.key`/`s.key` с тремя ID источников в трёх названных
  тестовых файлах; тесты/снимки целиком не исключаются.
- pip-audit 2.10.1 проверяет обычные, шрифтовые и защитные requirements вместе с
  разрешёнными транзитивными зависимостями. Ошибка сервиса/инструмента не считается
  чистым результатом. `dependency-audit.json` сохраняет просмотренные версии.
- Gitleaks и CodeQL CLI скачиваются по фиксированным версиям с проверкой SHA-256.
  Обновление бинарников в `install-tools.sh` требует проверки официального release
  и его digest. Dependabot не обновляет эти две shell-константы автоматически.

## Apps Script: прямое извлечение `.gs`

CodeQL CLI 2.27.6 запускается с `LGTM_INDEX_FILETYPES=.gs:JS`. Исходники не
переименовываются и не объединяются: пути и строки результатов остаются `.gs`.
`scan_apps_script.py` для каждого найденного `team/apps_script/**/*.gs` требует:

1. Наличие AST `TopLevel` по запросу `Coverage.ql` в фактической базе.
2. Наличие ровно одного исходного файла в `src.zip` и совпадение его байтов.
3. Успех изолированного контрольного примера: вход `doGet(e).parameter` должен
   достигать `HtmlService.createHtmlOutput`, а SARIF должен указывать на `canary.gs`.

Отдельный запрос моделирует поля `parameter`, `parameters`, `queryString`,
`postData.contents` обработчиков `doGet`/`doPost` как недоверенные источники и
`HtmlService.createHtmlOutput` как HTML-приёмник. Это ограниченная модель,
не полный анализ авторизации или всех Google API. Дополнительно выполняется
стандартный JavaScript code-scanning suite на базе с исходными `.gs`.
Любая находка требует разбора и завершает CI ошибкой; правила не подавляются.

Контрольный код анализируется статически в отдельной временной базе и не
исполняется. Анализ не отправляет форму и не обращается к Google-таблице.

Артефакт **apps-script-security** хранится 14 дней и содержит:

- `apps-script-coverage.json`: SHA коммита, перечень/хеши исходников и доказанный AST;
- `apps-script.sarif`: результаты CodeQL с исходными путями/строками;
- `codeql-pack.lock.yml`: lockfile запроса; при библиотеках из bundle список
  дополнительных загрузок пуст, версия `javascript-all` 3.0.2 задана в `qlpack.yml`;
- `dependency-audit.json`: результат аудита зависимостей.

Действующий CodeQL default setup для Python, JS/HTML и Actions остаётся включённым.
Дополнительный анализ `.gs` блокирует PR через CI и публикует артефакт, **не загружает
SARIF в GitHub Code scanning**: default setup запрещает такую загрузку CodeQL.
Это не обход ограничения переименованием инструмента. Для объединения результатов
в Security UI позже нужен отдельный проверенный переход на advanced setup; для
работы этих дополнительных CI-проверок переключение настроек не требуется.

## Локальная проверка

Python 3.12+, Git, Gitleaks 8.30.1 и CodeQL bundle 2.27.6:

```powershell
python -m pip install -r requirements-security.txt
python security/check_action_pins.py
python -m unittest discover -s security/tests
python security/scan_secrets.py
python security/audit_dependencies.py
python security/scan_apps_script.py
```

Результаты по умолчанию пишутся в игнорируемый `.pilot/security-ci/`.
Установленные рабочие пакеты сканеру секретов не передаются: проверяются только
Git-отслеживаемый снимок и диапазон коммитов, а не содержимое пользовательского диска.

Источники:
[параметр extractor в закреплённой версии](https://github.com/github/codeql/blob/codeql-cli/v2.27.6/javascript/extractor/src/com/semmle/js/extractor/AutoBuild.java),
[защита Actions](https://docs.github.com/en/actions/reference/security/secure-use),
[ограничение default setup](https://docs.github.com/en/code-security/reference/code-scanning/sarif-files/troubleshoot-sarif-uploads/default-setup-enabled).
