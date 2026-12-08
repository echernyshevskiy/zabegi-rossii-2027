# Настройки перед этапами 2 и 3

Эти действия выполняет владелец. На этапе 1 настройки не менялись. Ключи, токены
и содержимое секретов не отправляйте в чат. Достаточно сообщить, какие пункты выполнены.

## Этап 2: приложение GitHub

1. Откройте [Settings → Developer settings → GitHub Apps](https://github.com/settings/apps)
   своего аккаунта → **New GitHub App**.
2. **GitHub App name**: `echernyshevskiy-zabegi-bot`. Если имя занято, добавьте суффикс.
   **Homepage URL**: `https://github.com/echernyshevskiy/zabegi-rossii-2027`.
   Callback URL не заполняйте; авторизация пользователей этому боту не нужна.
3. В **Webhook** снимите **Active**. Внешний сервер и подписки на события не нужны:
   приложение будет использоваться существующими GitHub Actions.
4. В **Repository permissions** укажите **Contents: Read and write**,
   **Pull requests: Read and write**, **Issues: Read-only**.
   **Metadata: Read-only** GitHub добавляет обязательно. Остальное — **No access**;
   права организации и аккаунта не выдавайте.
5. **Where can this GitHub App be installed? → Only on this account** → **Create GitHub App**.
6. Сохраните значение **App ID** со страницы приложения, а не Client ID.
   Откройте **Credentials → Key pairs → New key**: скачается PEM-файл.
   В прежнем варианте интерфейса это **General → Private keys → Generate a private key**.
7. В меню приложения нажмите **Install App** → **Install** рядом со своим аккаунтом →
   **Only select repositories** → выберите только `zabegi-rossii-2027` → **Install**.
8. Откройте репозиторий → **Settings → Secrets and variables → Actions → Secrets →
   New repository secret**. Создайте два секрета:
   - **Name**: `ZABEGI_APP_ID`, **Secret**: App ID.
   - **Name**: `ZABEGI_APP_PRIVATE_KEY`, **Secret**: всё содержимое PEM-файла,
     включая первую и последнюю строки.
   Нажимайте **Add secret** для каждого. PEM храните в защищённом месте, вне репозитория.
9. Сообщите: «Приложение установлено только на репозиторий, оба секрета добавлены».
   Код этапа 2 можно подготовить заранее; после настройки я проверю создание обычных PR бота,
   автоматические проверки и отсутствие ключей в журналах. Самостоятельно секреты не создаю.

### Разрешить автоматический запуск доверенной проверки данных

С 2 декабря 2026 года GitHub блокирует `pull_request_target` по умолчанию в публичных
репозиториях без применимой политики событий. При первой проверке нашего репозитория список политик
был пуст; автоматические запуски заканчивались `startup_failure` до первого задания.
Это не ошибка ключа приложения и не несовпадение данных.

**Для этого репозитория настройка уже выполнена владельцем:** 8 декабря создана и
проверена активная политика №26959, ограниченная нужным файлом и двумя событиями.
Автоматические положительный и отрицательный тесты прошли. Повторно создавать политику
не нужно; порядок ниже сохранён для восстановления настройки при необходимости.

Владелец открывает **Settings → Actions → Policies**, создаёт политику и задаёт:

- название: `Разрешить доверенную проверку данных PR`;
- **Enforcement: Active**;
- область workflow: только `.github/workflows/validate-catalog-pr.yml`, без исключений;
- **Restrict events / Allowed events**: `pull_request_target` и `workflow_dispatch`;
- ограничение исполнителей (**Restrict actors**) не добавлять, чтобы политика не
  заблокировала приложение, владельца или обычные PR.

Если удобнее терминал, из корня этой ветки репозитория выполните под аккаунтом владельца:

```powershell
gh api --method POST repos/echernyshevskiy/zabegi-rossii-2027/actions/policies --input reviews/allow-trusted-data-checks-policy.json
```

Это альтернативные способы создать одну и ту же политику; используйте один.
[Готовый JSON](allow-trusted-data-checks-policy.json) ограничен единственным файлом.
Он не меняет защиту main, права приложения или требования проверок.
После сохранения сообщите о готовности: я прочитаю политику через API и проверю
автоматический повтор на тестовых PR. Сам настройки не меняю.

Основание: [уведомление GitHub от 2 декабря](https://blog.github.com/changelog/2026-12-02-github-actions-will-block-pull-request-target-by-default-in-affected-public-repo/),
[управление политиками](https://docs.github.com/en/actions/how-tos/administer/control-workflow-execution),
[схема API](https://docs.github.com/en/rest/actions/policies).

Проверить настроенный или перевыпущенный ключ после принятия PR этапа 2 можно через
**Actions → Diagnose sources and app access → Run workflow → app_test: access**.
Этот вариант только читает сведения о приложении и доступном репозитории. Токен имеет
только Contents: Read. Диагностика не создаёт PR, ветки или коммиты.

Исключение, согласованное владельцем: уведомление о недоступности источников создаёт Issue
встроенным токеном. `issues: write` выдано только заданию этого уведомления. Приложение
сохраняет **Issues: Read-only**; создание PR и запись очереди выполняются приложением.

Ключ приложения долгоживущий; короткий срок имеет получаемый по нему токен установки.
Для перевыпуска: создайте новый ключ тем же способом, откройте секрет
`ZABEGI_APP_PRIVATE_KEY` → **Update** и замените содержимое. После успешной проверки
нового ключа удалите старую пару ключей в настройках приложения (**Delete**).
App ID и установка остаются прежними.

Порядок создания, установки и хранения ключей проверен по
[регистрации приложения](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app),
[установке приложения](https://docs.github.com/en/apps/using-github-apps/installing-your-own-github-app) и
[управлению ключами](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/managing-private-keys-for-github-apps).

## Этап 3: один набор правил main без исключений

Исполнитель продолжает работать под аккаунтом владельца. Одобрение PR не требуется.
Сливает PR только владелец по договорённости: исполнитель сообщает «готово к слиянию»
со ссылкой и временем создания PR. Бот слияние не выполняет. Новый аккаунт сейчас не нужен.
Запасной вариант с отдельным аккаунтом перенесён в [памятку](../OWNER.md#запасной-вариант-отдельный-аккаунт-исполнителя).

1. Репозиторий → **Settings → Rules → Rulesets → Обязательная сборка PR**.
   Переименуйте существующий набор, например в `main — PR и проверки`.
   **Enforcement status: Active**. Новый дополнительный набор создавать не нужно.
2. **Target branches**: только **Default branch** (main), без исключений.
3. **Bypass list** должен быть полностью пустым. Удалите из него всех, включая
   **Repository admin**, владельца, приложения, роли и команды, если они добавлены.
4. В **Branch rules** включите **Require a pull request before merging**.
   **Required approvals: 0**. **Require review from Code Owners** и
   **Require approval of the most recent reviewable push** выключены.
   Требования обязательного одобрения другими настройками тоже не включайте.
   CODEOWNERS для текущего варианта не нужен: автор не может одобрить собственный PR.
   Флажок **Require extra approval for unattributed changes** при нуле обязательных
   одобрений не действует; его можно оставить включённым. Это подтверждено тестом
   и [документацией GitHub](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets).
5. Включите **Require status checks to pass**. Добавьте и подтвердите все четыре:
   `build-and-test`, `Current catalogue prices`, `Current registration status`,
   `Current schedule and course facts`. Источник каждого — **GitHub Actions**,
   если предлагается выбрать приложение-источник. Не выбирайте приложение бота:
   результаты проверок публикует GitHub Actions.
6. Включите **Restrict deletions** и **Block force pushes**.
   **Restrict updates** оставьте выключенным: при пустом Bypass list это правило
   запретило бы и обычное слияние зелёных PR. Запрет прямой записи обеспечивает
   **Require a pull request before merging** без обхода.
7. Нажмите **Save changes**. Сообщите о сохранении. Я проверю через API: набор активен,
   выбран main, обходов нет, approvals=0 и включены все четыре проверки.
8. Только после этой проверки откройте **Settings → Branches → Branch protection rules**.
   У старого правила для main нажмите **Delete** и подтвердите удаление.
   Новая защита уже должна действовать, чтобы main не оставался без защиты.
   В **Settings → Rules → Rulesets** должен остаться один активный набор для main;
   остальные наборы, если есть, тоже не должны дублировать защиту main.
9. Для безопасной проверки отказа записи создайте в интерфейсе временную ветку
   `test/main-rules` от main. В том же наборе через **Target branches → Add a target →
   Include by pattern** временно добавьте точный шаблон `test/main-rules` и сохраните.
   Я проверю попытку прямого пуша под аккаунтом владельца и от приложения именно в эту
   тестовую ветку, а также блокировку PR с красной обязательной проверкой. Ошибки сохраню
   в отчёте, тестовые PR закрою без слияния. Боевую main проверю чтением правил через API.
   После проверки удалите временную цель из набора; затем временную ветку можно удалить.
10. Финальная проверка: в main действует один набор, старая защита удалена, обходов нет;
    красный PR блокируется, зелёный предлагает **Merge** без ожидания одобрения.
    Нажимает Merge владелец. Исполнитель указывает время создания каждого PR в отчёте.

При работе под одним аккаунтом настройки не различают действия владельца и исполнителя.
Поэтому запрет прямого пуша действует на обоих, а договорённость «не сливать самому»
проверяется по истории PR. Ни настройки, ни секреты исполнитель самостоятельно не меняет.

Поля и порядок настройки проверены по
[созданию Ruleset](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository) и
[доступным правилам](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets).

Сначала завершите настройку приложения для этапа 2. Правила этапа 3 включаются владельцем
по этой инструкции; отдельный аккаунт и обязательное одобрение сейчас не включаются.
