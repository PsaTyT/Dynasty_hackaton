# RegRadar — Backend

REST API для веб-приложения «Регуляторный радар» (кейс Сбер 5: RegTech, мониторинг
нормативных документов, RAG).

Бэкенд извлекает текст, сверяет даты и реквизиты, анализирует условия в GigaChat 2 Pro
и сохраняет отчёт с фрагментами документа. Также ведёт организации, роли, нормативные
требования, задачи, отчёты, приглашения, уведомления и журнал действий.

## Что входит в бэкенд

- регистрация и вход пользователя (пароли PBKDF2, сессионные токены в БД), профиль, смена пароля;
- регистрация организации (создатель становится `admin`), поля компании, участники и роли;
- система ролей и прав (RBAC): `admin`, `analyst`, `manager`, `viewer`;
- документы организации (PDF, DOC, DOCX): проверки формата/размера/читаемости, хранение, БД, статусы;
- GigaChat-анализ документа и JSON-отчёт (`document_analysis.py`, `ai_client.py`);
- нормативные требования (мониторинг): CRUD, фильтры и поиск;
- задачи (план действий): ответственный, срок, приоритет, статусы;
- сводные отчёты по организации;
- приглашения в организацию по одноразовому токену;
- уведомления и журнал аудита;
- CORS и REST/JSON — рассчитано на отдельный веб-фронт.

## Чего НЕТ в бэкенде (зона ИИ и фронта)

- HTML/JS-интерфейс — фронтенд;
- семантический индекс нормативных актов и классификация публикаций — зона ИИ;
- автоматический сбор публикаций из внешних источников и планировщик — следующий этап;
- OCR сканированных PDF — следующий этап.

## Структура репозитория

```text
regulatory-radar-backend/
├── app/
│   ├── main.py          # точка входа FastAPI: CORS, lifespan, подключение роутеров
│   ├── config.py        # настройки: пути, лимиты, TTL, статусы, env (в т.ч. AI_*)
│   ├── db.py            # SQLite: users, organizations, memberships, sessions, documents,
│   │                    #        requirements, tasks, audit_log, invitations, notifications
│   ├── security.py      # PBKDF2-пароли, токены, матрица прав ROLE_PERMS
│   ├── deps.py          # current_user, check_perm, права на уровне организации/любой орг.
│   ├── schemas.py       # Pydantic-модели запросов/ответов (OpenAPI)
│   ├── router_auth.py   # /api/auth: register, login, logout, me, профиль, смена пароля
│   ├── router_orgs.py   # /api/orgs: организации, участники, роли, журнал аудита
│   ├── router_docs.py   # /api/documents: загрузка, список, скачивание, статус, анализ, отчёт
│   ├── router_requirements.py  # /api/requirements: нормативные требования (мониторинг)
│   ├── router_tasks.py  # /api/tasks: задачи и назначение ответственных
│   ├── router_reports.py # /api/reports: сводка по организации
│   ├── router_invitations.py # приглашения по токену
│   ├── router_notifications.py # уведомления пользователя
│   ├── checks.py        # проверки формата/размера/читаемости файла
│   ├── storage.py       # хранение файлов в uploads/, временные файлы
│   ├── ai_client.py     # GigaChat API и структурированные ответы
│   ├── document_analysis.py  # обработка документа и сборка отчёта
│   ├── document_facts.py     # сверка дат и реквизитов
│   └── legacy_word.py        # чтение текста Word 97–2003
├── tests/               # офлайн-тесты: test_api.py, test_features.py, ...
├── scripts/make_samples.py  # генерация демо-файлов PDF/DOCX
├── sample_data/         # демо-документы для ручной проверки
├── conftest.py          # чтобы pytest видел пакет app
├── requirements.txt     # зависимости
├── .env.example         # шаблон переменных окружения (ключ AI)
├── .gitignore
└── run.py               # запуск сервера
```

`uploads/` и `radar.db` создаются автоматически при первом запуске и в git не попадают.

## Как устроен код

**`security.py`** — пароли и права.
- `hesh_parol` / `proverit_parol` — PBKDF2-SHA256 (200 000 итераций, соль).
- `novyj_token` / `hesh_token` — токен сессии (32 байта URL-safe), в БД только SHA-256.
- `ROLE_PERMS` — матрица: роль → набор прав.

**`deps.py`** — доступ.
- `current_user` — токен из `Authorization: Bearer ...` (или cookie), проверка срока сессии.
- `check_perm(user, org_id, perm)` — членство в организации + право роли, иначе `403`.
- `require_perm_anywhere` — право хотя бы в одной организации (для глобальных требований).

**`router_auth.py`** — регистрация, вход, выход, `/me`, `PATCH /me` (имя), смена пароля.

**`router_orgs.py`** — создание организации (создатель = `admin`), поля компании
(`name`, `inn`, `country`, `industry`, `site`, `contact_email`), `PATCH` настроек,
участники: добавить по email / сменить роль / удалить, журнал действий.
Защита: нельзя убрать/удалить последнего `admin`.

**`router_docs.py`** — документы привязаны к организации. Загрузка проверяет формат
(`.pdf`, `.doc`, `.docx`), размер (1 байт–15 МБ) и читаемость. Статус `pending`.
Анализ запускается через `?analyze=true` или `POST /{id}/analysis` и выполняется
фоновым обработчиком; результат — JSON-отчёт. Доступ и действия — по роли.

**`router_requirements.py`** — каталог нормативных требований (глобальный). Создание/
правка/удаление — при праве `requirement.manage` хотя бы в одной организации.
Фильтры: `status`, `category`, `q`, `applicability`, `published_from`, `published_to`.

**`router_tasks.py`** — задачи организации: создание/назначение/удаление при
`task.manage`; руководители видят все задачи, остальные — только свои; исполнитель
может менять статус своей задачи (`task.update_own`).

**`router_reports.py`** — сводка по организации: документы, результаты анализа,
требования, задачи, число участников.

**`router_invitations.py`** — приглашение по email с одноразовым токеном и сроком
(по умолчанию 7 дней). Принятие — только пользователем с тем же email; создаётся
`membership`. Токен показывается один раз (отправка писем — следующий этап).

**`router_notifications.py`** — уведомления пользователя: назначение задачи,
добавление/смена роли/удаление из организации, принятие приглашения; отметка
«прочитано».

**`db.py`** — SQLite, миграции на лету: колонки `documents` (`org_id`, `uploaded_by`,
`analysis_requested`, `analysis_report`) и `organizations` (`country`, `industry`,
`site`, `contact_email`). Таблицы: `users`, `organizations`, `memberships`, `sessions`,
`documents`, `requirements`, `tasks`, `audit_log`, `invitations`, `notifications`.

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
- Сервер слушает `0.0.0.0:8000` — фронт может ходить с любого origin (CORS открыт).

Для фронтенда: базовый URL `http://127.0.0.1:8000`, авторизация через заголовок
`Authorization: Bearer <token>`.

## API

### Авторизация и профиль

| Метод | Путь | Назначение |
| --- | --- | --- |
| POST | `/api/auth/register` | регистрация: `{email, password, display_name}` → `{token, user}` |
| POST | `/api/auth/login` | вход: `{email, password}` → `{token, user}` |
| POST | `/api/auth/logout` | выход (удаляет сессию) |
| GET | `/api/auth/me` | текущий пользователь + его организации |
| PATCH | `/api/auth/me` | изменить имя: `{display_name}` |
| POST | `/api/auth/change-password` | смена пароля: `{old_password, new_password}` |

### Организации, участники, приглашения, аудит

| Метод | Путь | Право | Назначение |
| --- | --- | --- | --- |
| POST | `/api/orgs` | — | создать организацию (поля: name, inn, country, industry, site, contact_email) |
| GET | `/api/orgs` | — | мои организации |
| GET | `/api/orgs/{id}` | членство | организация + моя роль |
| PATCH | `/api/orgs/{id}` | org.manage | изменить поля организации |
| GET | `/api/orgs/{id}/members` | членство | участники |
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
| GET | `/api/documents?org_id=` | document.read | список; фильтры `status`, `limit`, `offset` |
| GET | `/api/documents/{id}` | document.read | карточка документа |
| POST | `/api/documents/{id}/analysis` | document.update | запустить/повторить GigaChat-анализ |
| GET | `/api/documents/{id}/report` | document.read | JSON-отчёт после анализа |
| GET | `/api/documents/{id}/download` | document.read | скачать исходный файл |
| PATCH | `/api/documents/{id}/status` | document.update | сменить статус (если анализ не запущен) |
| DELETE | `/api/documents/{id}` | document.delete | удалить документ |

### Нормативные требования (мониторинг)

| Метод | Путь | Право | Назначение |
| --- | --- | --- | --- |
| POST | `/api/requirements` | requirement.manage | создать требование |
| GET | `/api/requirements` | — | список; фильтры `status`, `category`, `q`, `applicability`, `published_from`, `published_to`, `limit`, `offset` |
| GET | `/api/requirements/{id}` | — | требование по ID |
| PATCH | `/api/requirements/{id}` | requirement.manage | изменить/сменить статус |
| DELETE | `/api/requirements/{id}` | requirement.manage | удалить |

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
| GET | `/api/reports/summary?org_id=` | report.read | сводка по организации |
| GET | `/api/notifications` | — | мои уведомления (`unread_only`) |
| PATCH | `/api/notifications/{id}/read` | — | отметить прочитанным |
| POST | `/api/notifications/read-all` | — | прочитать все |

## Роли и права

| Право | admin | analyst | manager | viewer |
| --- | --- | --- | --- | --- |
| org.manage (настройки организации) | ✓ | — | — | — |
| member.manage (участники) | ✓ | — | — | — |
| invitation.manage | ✓ | — | — | — |
| audit.read | ✓ | — | — | — |
| document.upload | ✓ | ✓ | — | — |
| document.read | ✓ | ✓ | ✓ | ✓ |
| document.update (статус, анализ) | ✓ | ✓ | ✓ | — |
| document.delete | ✓ | ✓ | — | — |
| requirement.read | ✓ | ✓ | ✓ | ✓ |
| requirement.manage | ✓ | ✓ | — | — |
| task.manage | ✓ | ✓ | — | — |
| task.read | ✓ | ✓ | ✓ | ✓ |
| task.update_own | — | — | ✓ | — |
| report.read | ✓ | ✓ | ✓ | ✓ |

Соответствие ролям из полного ТЗ: `admin` ≈ OWNER/ORG_ADMIN, `analyst` ≈
COMPLIANCE_MANAGER, `manager` ≈ EMPLOYEE, `viewer` ≈ VIEWER (в интерфейсе и API
используются четыре роли).

## Статусы

- **Документ:** `pending` → `processing` → `ready` / `failed`.
- **Требование:** `new` / `reviewing` / `processed`.
- **Задача:** `new` / `in_progress` / `review` / `done`; приоритет `low` / `medium` / `high`.
- **Приглашение:** `pending` → `accepted` / `expired` (срок по умолчанию 7 дней).

Фоновый обработчик анализа обновляет статус документа и сохраняет JSON-отчёт в SQLite.
После перезапуска незавершённые проверки получают статус `failed`, их можно повторить.

## Тесты (офлайн)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

39 тестов, сеть не нужна. Используются временные пути через env
(`RADAR_DB`, `RADAR_UPLOADS`, `RADAR_MAX_MB`). Ответы GigaChat подменяются в тестах.
Новые возможности проверяются в `tests/test_features.py`.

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

- Сканированные PDF (без текстового слоя) загружаются, но текст не извлекается — нужен OCR.
- Из DOC извлекается основной текст Word 97–2003. Переходы по ссылкам и встроенные объекты не обрабатываются.
- Хранилище — локальный диск (для продакшена — S3/MinIO).
- БД — SQLite (для продакшена — PostgreSQL).
- Фоновая обработка рассчитана на один процесс бэкенда.
- Приглашения пока не отправляются письмом: токен возвращается при создании.
- Автоматический сбор публикаций из внешних источников и планировщик не реализованы.

## Задел на будущее

- автоматический сбор публикаций и планировщик мониторинга источников;
- эмбеддинги/RAG для поиска по внутренним документам;
- отправка приглашений по email и подтверждение почты;
- OCR, PostgreSQL, S3/MinIO, очередь задач;
- расширенные права по документам и отчёты с экспортом в PDF.
