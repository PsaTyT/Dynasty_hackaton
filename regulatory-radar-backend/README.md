# RegRadar — Backend

REST API для веб-приложения «Регуляторный радар» (кейс Сбер 5: RegTech, мониторинг
нормативных документов, RAG).

Бэкенд извлекает текст, сверяет даты и реквизиты, анализирует условия в GigaChat 2 Pro
и сохраняет отчёт с фрагментами документа. Также ведёт организации, роли, нормативные
требования, задачи, отчёты, приглашения, уведомления и журнал действий, собирает
публикации из RSS/Atom/JSON-источников по расписанию, отправляет письма и экспортирует
сводный отчёт в PDF.

## Что входит в бэкенд

- регистрация и вход пользователя (пароли PBKDF2, сессионные токены в БД), профиль, смена пароля;
- подтверждение email, сброс пароля, приглашения по одноразовому токену; письма через SMTP или `outbox.log`;
- регистрация организации (создатель становится `OWNER`), поля компании, участники и роли;
- система ролей и прав (RBAC), 5 ролей из ТЗ: `OWNER`, `ORG_ADMIN`, `COMPLIANCE_MANAGER`, `EMPLOYEE`, `VIEWER`;
- документы организации (PDF, DOC, DOCX): проверки формата/размера/читаемости, хранение, БД, статусы;
- GigaChat-анализ документа и JSON-отчёт (`document_analysis.py`, `ai_client.py`);
- мониторинг источников (RSS/Atom/JSON/HTML): CRUD, расписание, ручная проверка, дедупликация, backoff при ошибках;
- нормативные требования (мониторинг): CRUD, фильтры и поиск;
- задачи (план действий): ответственный, срок, приоритет, статусы;
- отчёты по организации: сводка, документы, риски, распределение задач, требования за период (JSON и PDF);
- ACL документов: `org` / `restricted`, выдача доступа выбранным сотрудникам;
- профиль: имя, должность, смена email с подтверждением, настройки уведомлений, активная организация;
- уведомления (включая готовность анализа и новые публикации) и журнал аудита;
- безопасность: лимиты попыток входа, парольная политика, security-заголовки, CORS-whitelist, управление сессиями;
- CORS и REST/JSON — рассчитано на отдельный веб-фронт.

## Чего НЕТ в бэкенде (зона ИИ и фронта)

- HTML/JS-интерфейс — фронтенд;
- семантический анализ/RAG и классификация публикаций — зона ИИ.

## Структура репозитория

```text
regulatory-radar-backend/
├── app/
│   ├── main.py          # точка входа FastAPI: CORS, lifespan, подключение роутеров
│   ├── config.py        # настройки: пути, лимиты, TTL, статусы, env (в т.ч. AI_*)
│   ├── db.py            # SQLite: users, organizations, memberships, sessions, documents,
│   │                    #        requirements, tasks, audit_log, invitations, notifications
│   ├── security.py      # PBKDF2-пароли, токены, матрица прав ROLE_PERMS, парольная политика
│   ├── ratelimit.py     # лимиты попыток (счётчики в памяти процесса)
│   ├── deps.py          # current_user, check_perm, права на уровне организации/любой орг.
│   ├── schemas.py       # Pydantic-модели запросов/ответов (OpenAPI)
│   ├── router_auth.py   # /api/auth: register, login, logout, me, профиль, смена пароля
│   ├── router_orgs.py   # /api/orgs: организации, участники, роли, журнал аудита
│   ├── router_docs.py   # /api/documents: загрузка, список, скачивание, статус, анализ, отчёт
│   ├── router_requirements.py  # /api/requirements: нормативные требования (мониторинг)
│   ├── router_sources.py  # /api/sources: источники мониторинга и ручная проверка
│   ├── router_tasks.py  # /api/tasks: задачи и назначение ответственных
│   ├── router_reports.py # /api/reports: сводка по организации (JSON и PDF)
│   ├── router_invitations.py # приглашения по токену
│   ├── router_notifications.py # уведомления пользователя
│   ├── monitoring.py    # RSS/Atom/JSON-парсер, проверка источников, планировщик
│   ├── mailer.py        # отправка писем (SMTP) или outbox.log
│   ├── pdf_report.py    # генерация сводного PDF-отчёта
│   ├── checks.py        # проверки формата/размера/читаемости файла
│   ├── storage.py       # хранение файлов в uploads/, временные файлы
│   ├── ai_client.py     # GigaChat API и структурированные ответы
│   ├── document_analysis.py  # обработка документа и сборка отчёта
│   ├── document_facts.py     # сверка дат и реквизитов
│   └── legacy_word.py        # чтение текста Word 97–2003
├── tests/               # офлайн-тесты: test_api, test_features, test_security, test_acl,
│                        #   test_reports_ext, test_profile_ext, test_e2e и др.
├── scripts/make_samples.py  # генерация демо-файлов PDF/DOCX
├── scripts/seed_demo.py     # демо-данные: организация, пользователи, требования, задачи
├── scripts/backup_db.py     # бэкап SQLite + uploads в backups/
├── sample_data/         # демо-документы для ручной проверки
├── conftest.py          # чтобы pytest видел пакет app
├── requirements.txt     # зависимости
├── .env.example         # шаблон переменных окружения
├── Dockerfile           # образ backend
├── .dockerignore
├── .gitignore
└── run.py               # запуск сервера
```

`uploads/` и `radar.db` создаются автоматически при первом запуске и в git не попадают.
В корне репозитория лежат `docker-compose.yml` и CI-workflow `.github/workflows/backend-tests.yml`.

## Как устроен код

**`security.py`** — пароли и права.
- `hesh_parol` / `proverit_parol` — PBKDF2-SHA256 (200 000 итераций, соль).
- `novyj_token` / `hesh_token` — токен сессии (32 байта URL-safe), в БД только SHA-256.
- `parol_dostatochno_nadezhnyj` — пароль от 8 символов, обязательно буква и цифра.
- `ROLE_PERMS` — матрица: роль → набор прав.

**`ratelimit.py`** — счётчики попыток в памяти процесса: блокировка входа после 5 неудач
по email (и отдельный лимит по IP), ограничения на регистрацию, сброс и переотправку писем.

**`deps.py`** — доступ.
- `current_user` — токен из `Authorization: Bearer ...` (или cookie), проверка срока сессии.
- `check_perm(user, org_id, perm)` — членство в организации + право роли, иначе `403`.
- `require_perm_anywhere` — право хотя бы в одной организации (для глобальных требований).

**`router_auth.py`** — регистрация, вход, выход, `/me`, `PATCH /me` (имя, должность),
смена пароля (отзывает другие сессии), подтверждение email, переотправка письма, сброс
пароля, смена email с подтверждением, настройки уведомлений, активная организация,
список сессий / logout-all / revoke-others (токены в `auth_tokens`).

**`router_orgs.py`** — создание организации (создатель = `OWNER`), поля компании
(`name`, `inn`, `country`, `industry`, `site`, `contact_email`), `PATCH` настроек,
участники: добавить по email / сменить роль / удалить, журнал действий.
`ORG_ADMIN` управляет только обычными сотрудниками (не может назначать/менять/удалять
`OWNER` и `ORG_ADMIN`). Защита: нельзя убрать/удалить последнего `OWNER`.

**`router_docs.py`** — документы привязаны к организации. Загрузка проверяет формат
(`.pdf`, `.doc`, `.docx`), размер (1 байт–15 МБ) и читаемость. Статус `pending`.
Анализ запускается через `?analyze=true` или `POST /{id}/analysis` и выполняется
фоновым обработчиком; результат — JSON-отчёт. Доступ и действия — по роли.
Для документа можно включить `access_level = restricted` — тогда его видят только автор,
администраторы/аналитики (`document.acl`) и явно допущенные сотрудники.

**`router_requirements.py`** — каталог нормативных требований (глобальный). Создание/
правка/удаление — при праве `requirement.manage` хотя бы в одной организации.
Фильтры: `status`, `category`, `q`, `applicability`, `published_from`, `published_to`.

**`router_tasks.py`** — задачи организации: создание/назначение/удаление при
`task.manage`; руководители видят все задачи, остальные — только свои; исполнитель
может менять статус своей задачи (`task.update_own`).

**`router_reports.py`** — сводка по организации: документы, результаты анализа,
требования, задачи, число участников. Дополнительно: отчёт по документам, список рисков
(находки `must_change` / `needs_review` / `insufficient_data`), распределение задач по
исполнителям, требования за период; PDF сводки и PDF по отчёту анализа документа.

**`router_invitations.py`** — приглашение по email с одноразовым токеном и сроком
(по умолчанию 7 дней). Принятие — только пользователем с тем же email; создаётся
`membership`. Токен показывается один раз (отправка писем — следующий этап).

**`router_notifications.py`** — уведомления пользователя: назначение задачи,
добавление/смена роли/удаление из организации, принятие приглашения, готовность
анализа документа, новые публикации из источников; отметка «прочитано».

**`router_sources.py` / `monitoring.py`** — источники мониторинга: CRUD, ручная
проверка, парсинг RSS/Atom/JSON и HTML-ссылок (`<a href>`), дедупликация по `external_id`,
уведомление OWNER / ORG_ADMIN / COMPLIANCE_MANAGER о новых публикациях. При ошибках — экспоненциальный backoff
(`fail_count`, `interval * 2^fail_count`, не более недели). Планировщик (фоновый поток)
проверяет активные источники по `interval_hours`; включается переменной
`RADAR_MONITORING_SCHEDULER`.

**`mailer.py`** — отправка писем через SMTP (переменные `SMTP_*`); если SMTP не задан,
письма пишутся в `outbox.log`. Используется для приглашений, подтверждения email и
сброса пароля.

**`pdf_report.py`** — генерация PDF: сводный отчёт организации и отчёт анализа документа
(reportlab, шрифт с кириллицей).

**`db.py`** — SQLite, миграции на лету: колонки `documents` (`org_id`, `uploaded_by`,
`analysis_requested`, `analysis_report`, `access_level`), `organizations` (`country`,
`industry`, `site`, `contact_email`), `users` (`email_verified`, `position`,
`notification_settings`, `active_org_id`), `requirements` (`source_id`, `external_id`),
`sources` (`fail_count`). Таблицы: `users`, `organizations`, `memberships`, `sessions`,
`documents`, `requirements`, `tasks`, `audit_log`, `invitations`, `notifications`,
`sources`, `auth_tokens`, `document_access`.

**`checks.py` / `storage.py`** — проверки файла и хранение в `uploads/{id}.{ext}`.

## Запуск локально (Windows PowerShell)

Рекомендуется Python 3.12 или 3.13. Если у вас установлен Python 3.14, сначала попробуйте команды ниже; при ошибке установки зависимостей используйте Python 3.13.

Откройте терминал в папке `regulatory-radar-backend` и выполните:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Активация окружения не обязательна. Такой способ также работает, если PowerShell запрещает запуск `Activate.ps1`. Все команды Python далее запускайте через ` .\.venv\Scripts\python.exe ` (без пробелов внутри команды).

В проекте зафиксирована версия FastAPI `0.115.12`: это исключает проблемный вызов OpenTelemetry `get_logger`, который возникал при установке FastAPI `0.165.1`.

## Поднятие сервера

```powershell
.\.venv\Scripts\python.exe run.py
```

- API: <http://127.0.0.1:8000>
- Swagger (ручная проверка): <http://127.0.0.1:8000/docs>
- Health: `GET /health`
- Сервер слушает `0.0.0.0:8000`.
- CORS: по умолчанию `*` (разработка); для продакшена задайте `RADAR_CORS_ORIGINS`.

Для фронтенда: базовый URL `http://127.0.0.1:8000`, авторизация через заголовок
`Authorization: Bearer <token>`.

## Безопасность

- Пароли: PBKDF2-SHA256 (200 000 итераций, соль); политика — от 8 символов, буква и цифра.
- Сессии: случайные токены, в БД только SHA-256, TTL; смена пароля отзывает остальные сессии;
  есть список сессий, `logout-all`, отзыв других сессий.
- Брутфорс: после 5 неудачных входов по email — блокировка на 15 минут; лимиты на регистрацию,
  сброс и переотправку писем (счётчики в памяти процесса).
- RBAC + проверка членства; ACL документов (`restricted` + выдача доступа).
- SQL: параметризованные запросы и белые списки полей.
- Security-заголовки (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`,
  `Permissions-Policy`, `Cross-Origin-Opener-Policy`), `Cache-Control: no-store` для `/api`.
- CORS-whitelist через `RADAR_CORS_ORIGINS`.
- Для продакшена: HTTPS за reverse-proxy, строгий CORS, SMTP и внешний rate limiter (Redis).

## Docker

Из корня репозитория:

```powershell
docker compose up --build
```

Или вручную:

```powershell
cd regulatory-radar-backend
docker build -t regradar-backend .
docker run -p 8000:8000 -v radar_data:/data regradar-backend
```

БД и uploads живут в `/data` (volume). CI для тестов: `.github/workflows/backend-tests.yml`.

С PostgreSQL (опционально):

```powershell
docker compose -f docker-compose.yml -f docker-compose.postgres.yml up --build
```

## PostgreSQL (опционально)

По умолчанию используется SQLite. Если задан `DATABASE_URL=postgresql://...` (в `.env`
или окружении), приложение работает через PostgreSQL (драйвер `psycopg`). Схема и миграции
создаются автоматически при старте. Пример: `postgresql://regradar:regradar@localhost:5432/regradar`.

Проверено: весь набор тестов проходит и на SQLite, и на PostgreSQL 16.2
(`DATABASE_URL=postgresql://...` → `pytest -q`). В CI для этого отдельный job `test-postgres`.

## Инфраструктура

- SQLite: режим WAL и `busy_timeout=5s`; периодическая очистка истёкших сессий,
  токенов подтверждения и приглашений (`db.cleanup_expired`).
- PostgreSQL: opt-in через `DATABASE_URL` (`psycopg`), тот же набор SQL; `docker-compose.postgres.yml`.
- `/health` проверяет БД и возвращает `{"status":"alive","db":"ok","version":"0.3.0"}`;
  Docker `HEALTHCHECK` использует его.
- Docker: non-root пользователь `regradar`, volume `/data`, healthcheck образа; compose с `init: true`.
- CI (`.github/workflows/backend-tests.yml`): установка зависимостей, `compileall`, `pip check`,
  pytest на SQLite + отдельный job `test-postgres` на PostgreSQL 16.
- HTTPS: пример reverse-proxy `deploy/nginx.conf.example` (nginx + Let's Encrypt).
- Бэкап: `.\.venv\Scripts\python.exe scripts\backup_db.py` — копия SQLite (sqlite backup API)
  и `uploads/` в `backups/` (в git не попадает).
- Ограничения: rate limit — в памяти процесса; S3/MinIO и очередь — вне MVP.

## Демо-данные (seed)

```powershell
.\.venv\Scripts\python.exe scripts\seed_demo.py
```

Создаёт организацию «Демо-Банк», пользователей (пароль `Demo12345`), требования, задачи,
источник и демо-документ: `owner@regradar.demo` (OWNER), `admin@regradar.demo` (ORG_ADMIN),
`analyst@regradar.demo` (COMPLIANCE_MANAGER), `manager@regradar.demo` (EMPLOYEE),
`viewer@regradar.demo` (VIEWER). Повторный запуск безопасен.
## OCR сканированных PDF

На Windows x64 один раз выполните из папки бэкенда `powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\setup_ocr.ps1`. Скрипт распакует Tesseract и языковые модели в папку `.ocr` проекта. Права администратора не нужны. После подготовки папку `.ocr` можно перенести в бэкенд на другой компьютер с Windows x64.

На Linux установите [Tesseract 5](https://tesseract-ocr.github.io/tessdoc/Installation.html) с языковыми моделями `rus` и `eng`. Для нестандартного расположения движка и моделей задайте `RADAR_OCR_TESSERACT` и `RADAR_OCR_TESSDATA`.

Сервер использует текстовый слой PDF, когда он читается. Остальные страницы распознаются локально в загруженных документах и PDF официальных публикаций. Сохраняются номера страниц. Для одного PDF действует лимит в 60 страниц OCR и 150 секунд распознавания. Без Tesseract используется только текстовый слой.

## API

### Авторизация и профиль

| Метод | Путь | Назначение |
| --- | --- | --- |
| POST | `/api/auth/register` | регистрация: `{email, password, display_name}` → `{token, user}` |
| POST | `/api/auth/login` | вход: `{email, password}` → `{token, user}` |
| POST | `/api/auth/logout` | выход (удаляет сессию) |
| GET | `/api/auth/me` | текущий пользователь + его организации |
| PATCH | `/api/auth/me` | изменить имя/должность: `{display_name?, position?}` |
| POST | `/api/auth/change-password` | смена пароля: `{old_password, new_password}` (отзывает другие сессии) |
| POST | `/api/auth/verify-email` | подтвердить email: `{token}` |
| POST | `/api/auth/resend-verification` | переотправить подтверждение |
| POST | `/api/auth/forgot-password` | запросить сброс пароля: `{email}` |
| POST | `/api/auth/reset-password` | сбросить пароль: `{token, new_password}` |
| GET | `/api/auth/sessions` | мои активные сессии (`is_current`) |
| POST | `/api/auth/logout-all` | выйти из всех сессий |
| POST | `/api/auth/sessions/revoke-others` | отозвать все, кроме текущей |
| POST | `/api/auth/change-email` | сменить email: `{new_email, password}` |
| GET | `/api/auth/notification-settings` | настройки уведомлений |
| PATCH | `/api/auth/notification-settings` | изменить: `{tasks?, analysis?, monitoring?, membership?}` |
| PATCH | `/api/auth/active-org` | выбрать активную организацию: `{org_id}` |

### Организации, участники, приглашения, аудит

| Метод | Путь | Право | Назначение |
| --- | --- | --- | --- |
| POST | `/api/orgs` | — | создать организацию (поля: name, inn, country, industry, site, contact_email) |
| GET | `/api/orgs` | — | мои организации |
| GET | `/api/orgs/{id}` | членство | организация + моя роль |
| PATCH | `/api/orgs/{id}` | org.manage | изменить поля организации |
| GET | `/api/orgs/{id}/members` | member.view | участники + `documents_count`, `tasks_count` |
| POST | `/api/orgs/{id}/members` | member.manage | добавить по email: `{email, role}` |
| PATCH | `/api/orgs/{id}/members/{user_id}` | member.manage | сменить роль: `{role}` |
| DELETE | `/api/orgs/{id}/members/{user_id}` | member.manage | удалить участника |
| POST | `/api/orgs/{id}/invitations` | invitation.manage | приглашение: `{email, role}` → токен |
| GET | `/api/orgs/{id}/invitations` | invitation.manage | список приглашений |
| DELETE | `/api/orgs/{id}/invitations/{inv_id}` | invitation.manage | отменить приглашение |
| GET | `/api/invitations/my` | — | мои входящие приглашения |
| POST | `/api/invitations/accept` | — | принять: `{token}` |
| GET | `/api/orgs/{id}/audit` | audit.read | журнал действий (фильтр `action`) |

### Документы

| Метод | Путь | Право | Назначение |
| --- | --- | --- | --- |
| POST | `/api/documents/upload?org_id=&analyze=true` | document.upload | загрузка файла (multipart, поле `file`) |
| GET | `/api/documents?org_id=` | document.read | список; фильтры `status`, `q` (имя файла), `ext`, `uploaded_by`, `limit`, `offset` |
| GET | `/api/documents/{id}` | document.read | карточка документа |
| POST | `/api/documents/{id}/analysis` | document.update | запустить/повторить GigaChat-анализ |
| GET | `/api/documents/{id}/report` | document.read | JSON-отчёт после анализа |
| GET | `/api/documents/{id}/report.pdf` | document.read | PDF по отчёту анализа документа |
| GET | `/api/documents/{id}/download` | document.read | скачать исходный файл |
| PATCH | `/api/documents/{id}/status` | document.update | сменить статус (если анализ не запущен) |
| DELETE | `/api/documents/{id}` | document.delete | удалить документ |
| PATCH | `/api/documents/{id}/access-level` | document.acl | `{access_level: "org" \| "restricted"}` |
| GET | `/api/documents/{id}/access` | document.acl | список допущенных сотрудников |
| POST | `/api/documents/{id}/access` | document.acl | выдать доступ: `{user_id}` |
| DELETE | `/api/documents/{id}/access/{user_id}` | document.acl | отозвать доступ |

Для `restricted`-документа список `/api/documents` показывает его только автору,
`OWNER` / `ORG_ADMIN` и явно допущенным сотрудникам. Корпоративные документы
(`access_level = org`) видят `OWNER`, `ORG_ADMIN` и `COMPLIANCE_MANAGER`; `EMPLOYEE` —
только свои и выданные, `VIEWER` — только выданные. Каждое чтение `restricted`-документа
пишется в журнал аудита событием `document.read_restricted`.

### Нормативные требования (мониторинг)

| Метод | Путь | Право | Назначение |
| --- | --- | --- | --- |
| POST | `/api/requirements` | requirement.manage | создать требование |
| GET | `/api/requirements` | — | список; фильтры `status`, `category`, `q`, `applicability`, `published_from`, `published_to`, `limit`, `offset` |
| GET | `/api/requirements/{id}` | — | требование по ID |
| PATCH | `/api/requirements/{id}` | requirement.manage | изменить/сменить статус |
| DELETE | `/api/requirements/{id}` | requirement.manage | удалить |

### Источники мониторинга

| Метод | Путь | Право | Назначение |
| --- | --- | --- | --- |
| POST | `/api/sources?org_id=` | source.manage | добавить источник RSS/Atom/JSON: `{name, url, category?, applicability?, interval_hours?}` |
| GET | `/api/sources?org_id=` | source.read | список источников |
| GET | `/api/sources/{id}` | source.read | источник по ID |
| PATCH | `/api/sources/{id}` | source.manage | изменить источник |
| DELETE | `/api/sources/{id}` | source.manage | удалить источник |
| POST | `/api/sources/{id}/check` | source.manage | проверить источник сейчас и создать требования |

### Задачи (план действий)

| Метод | Путь | Право | Назначение |
| --- | --- | --- | --- |
| POST | `/api/tasks?org_id=` | task.manage | создать и назначить задачу |
| GET | `/api/tasks?org_id=` | task.read | список; руководитель видит все, остальные — свои; фильтры `status`, `assignee_id` |
| GET | `/api/tasks/{id}` | task.read | задача по ID |
| PATCH | `/api/tasks/{id}` | task.manage / task.update_own | изменить задачу; исполнитель — только статус своей |
| DELETE | `/api/tasks/{id}` | task.manage | удалить |

### Отчёты и уведомления

| Метод | Путь | Право | Назначение |
| --- | --- | --- | --- |
| GET | `/api/reports/dashboard?org_id=` | report.read | дашборд главной: документы/риски/задачи/требования + последние записи |
| GET | `/api/reports/summary?org_id=` | report.read | сводка по организации (JSON) |
| GET | `/api/reports/summary.pdf?org_id=` | report.read | сводка по организации (PDF-файл) |
| GET | `/api/reports/documents?org_id=` | report.read | документы: findings_total, by_status |
| GET | `/api/reports/risks?org_id=` | report.read | документы с потенциальными пробелами |
| GET | `/api/reports/tasks?org_id=` | report.read | распределение задач по исполнителям |
| GET | `/api/reports/requirements?org_id=&published_from=&published_to=` | report.read | требования за период |
| GET | `/api/notifications` | — | мои уведомления (`unread_only`) |
| PATCH | `/api/notifications/{id}/read` | — | отметить прочитанным |
| POST | `/api/notifications/read-all` | — | прочитать все |

## Роли и права

Пять ролей из ТЗ: `OWNER`, `ORG_ADMIN`, `COMPLIANCE_MANAGER`, `EMPLOYEE`, `VIEWER`.
Создатель организации автоматически получает `OWNER`.

| Право | OWNER | ORG_ADMIN | COMPLIANCE_MANAGER | EMPLOYEE | VIEWER |
| --- | --- | --- | --- | --- | --- |
| org.manage (настройки организации) | ✓ | ✓ | — | — | — |
| member.view (просмотр сотрудников) | ✓ | ✓ | ✓ | — | — |
| member.manage (участники) | ✓ | ✓ ограниченно | — | — | — |
| invitation.manage | ✓ | ✓ | — | — | — |
| audit.read | ✓ | ✓ | — | — | — |
| source.read | ✓ | ✓ | ✓ | ✓ | ✓ |
| source.manage | ✓ | ✓ | ✓ | — | — |
| document.upload | ✓ | ✓ | ✓ | ✓ | — |
| document.read (базовый доступ) | ✓ | ✓ | ✓ | ✓ | ✓ |
| document.read.all (все корпоративные документы) | ✓ | ✓ | ✓ | — | — |
| document.update (статус, анализ) | ✓ | ✓ | ✓ | — | — |
| document.update_own | — | — | — | ✓ | — |
| document.delete | ✓ | ✓ | ✓ | — | — |
| document.acl (уровень доступа и выдача доступа) | ✓ | ✓ | — | — | — |
| requirement.read | ✓ | ✓ | ✓ | ✓ | ✓ |
| requirement.manage | ✓ | ✓ | ✓ | — | — |
| task.read | ✓ | ✓ | ✓ | ✓ | ✓ |
| task.manage | ✓ | ✓ | ✓ | — | — |
| task.update_own | — | — | — | ✓ | — |
| report.read | ✓ | ✓ | ✓ | ✓ | ✓ |

Ограничения и видимость:
- `ORG_ADMIN` не может назначать/менять/удалять `OWNER` и `ORG_ADMIN` — только обычных сотрудников;
  приглашать `OWNER`/`ORG_ADMIN` может только `OWNER`.
- Последнего `OWNER` нельзя разжаловать или удалить.
- Корпоративные документы (`access_level = org`) видят `OWNER`, `ORG_ADMIN`, `COMPLIANCE_MANAGER`;
  `EMPLOYEE` — свои и выданные; `VIEWER` — только выданные через ACL.
- `restricted` документы видят только автор, `OWNER`/`ORG_ADMIN` и явно допущенные.
- `EMPLOYEE` может запускать анализ и менять статус только своих документов (`document.update_own`).
- Отчёты фильтруются по тем же правилам доступа к документам.

## Статусы

- **Документ:** `pending` → `processing` → `ready` / `failed`.
- **Требование:** `new` / `reviewing` / `processed`.
- **Задача:** `new` / `in_progress` / `review` / `done`; приоритет `low` / `medium` / `high`.
- **Приглашение:** `pending` → `accepted` / `expired` (срок по умолчанию 7 дней).
- **Источник:** `last_status` = `ok` / `error` (последняя проверка).
- **Email:** флаг `email_verified` у пользователя; токены подтверждения/сброса живут `RADAR_AUTH_TOKEN_TTL_H` часов.

Фоновый обработчик анализа обновляет статус документа и сохраняет JSON-отчёт в SQLite.
После перезапуска незавершённые проверки получают статус `failed`, их можно повторить.

## Тесты (офлайн)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

127 тестов, сеть не нужна. Используются временные пути через env
(`RADAR_DB`, `RADAR_UPLOADS`, `RADAR_MAX_MB`). Ответы GigaChat подменяются в тестах.
Новые возможности проверяются в `tests/test_features.py`, `tests/test_stage2.py`,
`tests/test_security.py`, `tests/test_acl.py`, `tests/test_reports_ext.py`,
`tests/test_profile_ext.py`, `tests/test_roles5.py`, `tests/test_final.py`;
сквозной сценарий — `tests/test_e2e.py`. Модули OCR, официальных публикаций,
сверки с источником и редакций покрыты `tests/test_pdf_ocr.py`,
`tests/test_official_editions.py`, `tests/test_edition_recheck.py`,
`tests/test_publication_impact.py`, `tests/test_norm_review.py`,
`tests/test_source_comparison.py`, `tests/test_pravo.py`,
`tests/test_consistency_rules.py`, `tests/test_dynamic_official_rules.py`.

Тесты проходят на двух СУБД: SQLite (по умолчанию) и PostgreSQL — задайте
`DATABASE_URL=postgresql://...` перед `pytest -q` (в CI это job `test-postgres`).

## Подключение GigaChat

Создайте `.env` из примера в корне `regulatory-radar-backend`, если файла ещё нет.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Вставьте **Authorization Key** из настроек проекта GigaChat API в поле `AI_API_KEY`.
Для личного проекта оставьте `AI_SCOPE=GIGACHAT_API_PERS`.
Адрес и модель по умолчанию — `https://api.giga.chat/v1` и `GigaChat-2-Pro`.
При ошибке проверки TLS укажите путь к официальному PEM-сертификату в `AI_CA_BUNDLE`.
[Инструкция по сертификатам GigaChat](https://developers.sber.ru/docs/ru/gigachat/certificates)

`app/ai_client.py` получает токен доступа по ключу и вызывает модель через
`inspect_document(chunks)` для проверки содержания и
`analyze_requirement(requirement_text, chunks)` для сопоставления с конкретным нормативным требованием.

## Демо через Swagger

1. В `/docs` зарегистрируйтесь или войдите через `/api/auth`, скопируйте `token` и вставьте в окно **Authorize**.
2. Создайте организацию через `POST /api/orgs` и скопируйте её `id`.
3. В `POST /api/documents/upload` заполните `org_id`, установите `analyze=true` и приложите учебный PDF, DOC или DOCX.
4. По `document.id` проверьте статус через `GET /api/documents/{id}`. Когда появится `ready`, откройте `GET /api/documents/{id}/report`.
5. Дополнительно: `POST /api/tasks?org_id=` (назначить ответственного), `GET /api/reports/summary?org_id=` (сводка), `GET /api/orgs/{id}/audit` (журнал), приглашения и уведомления.

## Ограничения

- Низкое качество скана может снизить точность OCR. Даты и цитаты важно сверять с оригиналом.
- Из DOC извлекается основной текст Word 97–2003. Переходы по ссылкам и встроенные объекты не обрабатываются.
- Хранилище — локальный диск (для продакшена — S3/MinIO).
- БД — SQLite по умолчанию или PostgreSQL при `DATABASE_URL`.
- Фоновая обработка и планировщик рассчитаны на один процесс бэкенда.
- Если SMTP не настроен, письма пишутся в `outbox.log`, а токены возвращаются в ответе (dev-режим).
- HTML-источники: извлекаются ссылки `<a href>` (без сложного скрейпинга).
- Лимиты попыток — в памяти процесса: при нескольких воркерах/рестарте сбрасываются (для продакшена — Redis).

## Задел на будущее

- эмбеддинги/RAG для поиска по внутренним документам и классификация публикаций;
- S3/MinIO и очередь задач;
- дополнительные форматы лент и версии отчётов.

## Сверка с источником

RegRadar ищет редакцию по номеру и дате акта. При достаточно близком фрагменте с изменённым текстом отчёт показывает статус «Требует проверки», цитату с номером абзаца или страницы и ссылку на проверенный источник. Регистр и различия в оформлении пробелов игнорируются.

Локальный каталог можно дополнить через `RADAR_REFERENCE_CATALOG` с путём к JSON-файлу. Формат записей совпадает с [примером каталога](app/reference_editions.json). Добавляйте в `passages` дословные отрывки конкретной редакции, а в `source_url` ссылку на её опубликованный текст. Для законов с одинаковыми номерами обязательно указывайте точную дату подписания.

Для произвольного документа можно загрузить эталонный PDF с текстовым слоем, DOC или DOCX в ту же организацию и вызвать `POST /api/documents/{doc_id}/report/compare?source_document_id={id}`. Это обновит готовый отчёт. Повторная сверка с тем же файлом заменяет её предыдущий результат. Поиск совпадающих фрагментов рассчитан на близкие цитаты. Свободный пересказ, удалённые целиком пункты и формулировки без подходящего эталона могут потребовать отдельной сверки.

## Редакции из официальной ленты

Планировщик ставит опубликованные акты за последние 90 дней в очередь загрузки. Сервер получает оригинальный текст портала правовой информации либо извлекает его из официального PDF, при необходимости используя OCR. Сервер сохраняет снимок публикации и использует для сверки положения, для которых удалось определить дату вступления в силу. При неизвестной дате или недоступном тексте публикация остаётся в ленте.

В карточке официальной публикации во вкладке «Изменения» видно, какие загруженные документы она может затронуть. Фоновая проверка начинает поиск после импорта текста акта, в том числе до подтверждения даты действия. Она работает локально и находит абзацы, пункты или страницы даже в файлах, для которых ещё не запускали ИИ-анализ. Результаты доступны по `GET /api/requirements/official/{id}/impact?org_id=...` участникам с правом чтения документов выбранной организации. Потенциальная связь служит основанием для сверки условий с источником.

Парсер автоматически подхватывает полные замены отслеживаемых положений: пунктов 2 и 3 статьи 367 ГК РФ, части 6 статьи 136 и статьи 140 ТК РФ. При подборе сервер проверяет даты публикации и вступления в силу. Предыдущие импортированные редакции остаются в базе. Для запуска на выбранную дату доступен параметр `as_of=ГГГГ-ММ-ДД` у `POST /api/documents/{doc_id}/report/norms/auto`. Покрытие прошлых редакций зависит от того, какие акты были импортированы.

Когда редакция вступает в силу, фоновая задача ищет затронутые документы среди готовых отчётов. Она локально сверяет формулировки с новой редакцией. При `RADAR_NORM_RECHECK_GIGACHAT=1` она также отправляет текст изменившейся нормы и только найденные абзацы из документов, для которых уже запускали ИИ-анализ. Страницы PDF и строки таблиц остаются на локальной сверке, когда парсер не выделяет отдельный абзац. Результат сохраняется в существующем отчёте. Задача учитывает явную фиксацию исторической даты и сохраняет предыдущий результат при ошибке. Повторная попытка доступна через 15 минут.
