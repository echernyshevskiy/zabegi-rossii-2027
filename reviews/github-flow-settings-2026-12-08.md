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
   После этого я подготовлю отдельный PR этапа 2 и проверю создание обычных PR бота,
   автоматические проверки и отсутствие ключей в журналах. До этого workflow бота не меняю.

Ключ приложения долгоживущий; короткий срок имеет получаемый по нему токен установки.
Для перевыпуска: создайте новый ключ тем же способом, откройте секрет
`ZABEGI_APP_PRIVATE_KEY` → **Update** и замените содержимое. После успешной проверки
нового ключа удалите старую пару ключей в настройках приложения (**Delete**).
App ID и установка остаются прежними.

Порядок создания, установки и хранения ключей проверен по
[регистрации приложения](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app),
[установке приложения](https://docs.github.com/en/apps/using-github-apps/installing-your-own-github-app) и
[управлению ключами](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/managing-private-keys-for-github-apps).

## Этап 3: доступ исполнителя

Нужен отдельный реальный GitHub-аккаунт, который вы выделите для работы исполнителя.
У Codex нет собственного личного GitHub-аккаунта; сейчас подключён аккаунт владельца.
До выхода из него сначала нужно определить логин отдельного аккаунта и способ входа.
Пароль и токены в чат передавать не нужно.

1. Репозиторий → **Settings → Collaborators → Add people** → введите выбранный логин →
   **Add … to this repository**. Получатель принимает приглашение.
   Это личный репозиторий: collaborator получает доступ на чтение и запись; выбора
   Maintain/Admin здесь нет. В репозитории организации нужно выбрать роль **Write**.
   См. [права личного репозитория](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/repository-access-and-collaboration/permission-levels-for-a-personal-account-repository).
2. После принятия приглашения согласуем переключение локального gh, Git и подключённого
   приложения на этот аккаунт. Смена только подписи коммитов не меняет автора PR.
   Войти под новым аккаунтом нужно и в используемом подключении GitHub.
3. Я подготовлю отдельный PR этапа 3 со строкой `* @echernyshevskiy` в
   `.github/CODEOWNERS`. Сначала владелец принимает этот файл в main, затем включает
   обязательное одобрение владельцем кода. В документацию проекта роли аккаунтов не добавляются.

## Этап 3: единый набор правил main

Сейчас одновременно действуют старое **Branch protection rule** (три результата данных)
и **Ruleset «Обязательная сборка PR»** (сборка, запрет удаления и force push).
Изменяем существующий Ruleset, чтобы не создавать третью защиту.

1. Репозиторий → **Settings → Rules → Rulesets → Обязательная сборка PR**.
   **Ruleset name** можно заменить на `main — PR и проверки`.
   **Enforcement status: Active**.
2. **Target branches**: оставьте только **Default branch** (сейчас это main), без исключений.
3. В **Branch rules** включите **Require a pull request before merging**:
   **Required approvals: 1**, **Require review from Code Owners**,
   **Dismiss stale pull request approvals when new commits are pushed**.
4. Включите **Require status checks to pass** и добавьте четыре обязательных результата:
   `build-and-test`, `Current catalogue prices`, `Current registration status`,
   `Current schedule and course facts`. Для каждого выберите источник **GitHub Actions**,
   если интерфейс предлагает приложение-источник. Подтвердите добавление каждого результата.
5. Оставьте **Restrict deletions** и **Block force pushes** включёнными.
6. Чтобы слить мог только владелец, включите **Restrict updates**. Одного одобрения
   владельца недостаточно для запрета боту нажать Merge после одобрения.
   В **Bypass list → Add bypass** выберите **Repository admin** → **Add Selected** →
   переключите **Always allow** на **For pull requests only**. В этом личном репозитории
   единственный администратор — владелец. Приложение бота, Write/Maintain и исполнителя
   в список не добавляйте. Этот вариант оставляет владельцу возможность слияния PR,
   а прямые изменения main запрещает и ему. Владелец должен пользоваться обычным Merge
   после зелёных проверок и одобрения, без обхода проверок.
7. Нажмите **Save changes**. Я сначала проверю, что новое правило активно и содержит
   все четыре проверки. Только после этого откройте **Settings → Branches →
   Branch protection rules** и удалите старое правило для main (**Delete** с подтверждением).
   Пока новая защита не проверена, старую не удаляйте.
8. Проверим PR исполнителя до и после одобрения владельца, отказы записи в main от
   исполнителя и приложения, запрет их слияния и сохранение четырёх обязательных результатов.
   Проверки отказа сначала проводятся на защищённой тестовой ветке с эквивалентными правилами;
   правила боевого main дополнительно сверяются через API. Не следует пробовать реальную
   запись в main до проверки защиты: при ошибке настройки она может пройти.
   Тестовые PR закроем без слияния, ошибки сохраним в отчёте.

Настройки обхода и ограничения обновлений описаны в
[создании Ruleset](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository) и
[доступных правилах](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets).

Начинайте с этапа 2. Этап 3 выполняется после перехода бота на приложение и выбора
отдельного аккаунта. Я не меняю эти настройки и не сливаю PR вместо владельца.
