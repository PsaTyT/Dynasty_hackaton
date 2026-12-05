# RegRadar — Backend

REST API для веб-приложения «Регуляторный радар» (кейс Сбер 5: RegTech, мониторинг
нормативных документов, RAG).

Бэкенд извлекает текст, сверяет даты и реквизиты, анализирует условия в GigaChat 2 Pro
и сохраняет отчёт с фрагментами документа.

## Что входит в бэкенд

- регистрация и вход пользователя (пароли PBKDF2, сессионные токены в БД);
- регистрация организации (создатель становится `admin`);
- система ролей и прав (RBAC): `admin`, `analyst`, `manager`, `viewer`;
- документы организации (PDF, DOC и DOCX): проверки формата, размера и читаемости, хранение, БД, статусы;
- CORS и REST/JSON — рассчитано на отдельный веб-фронт.

## Чего НЕТ в бэкенде (зона ИИ и фронта)

- семантический индекс нормативных актов и мониторинг их обновлений;
- HTML/JS-интерфейс — фронтенд;
- назначение ответственных и задачи — будущий этап.

## Структура репозитория

```text
regulatory-radar-backend/
├── app/
│   ├── main.py          # точка входа FastAPI: CORS, lifespan, подключение роутеров
│   ├── config.py        # настройки: пути, лимиты, TTL сессии, env (в т.ч. AI_*)
│   ├── db.py            # SQLite: users, organizations, memberships, sessions, documents
│   ├── security.py      # PBKDF2-пароли, токены, матрица прав ROLE_PERMS
│   ├── deps.py          # зависимости: current_user (кто ты), check_perm (что можно)
│   ├── schemas.py       # Pydantic-модели запросов/ответов (OpenAPI)
│   ├── router_auth.py   # /api/auth: register, login, logout, me
│   ├── router_orgs.py   # /api/orgs: организации, участники, роли
│   ├── router_docs.py   # /api/documents: загрузка, список, скачивание, статус, удаление
│   ├── checks.py        # проверки формата/размера/читаемости файла
│   ├── storage.py       # хранение файлов в uploads/, временные файлы
│   ├── ai_client.py     # GigaChat API и структурированные ответы
│   ├── document_analysis.py  # обработка документа и сборка отчёта
│   ├── document_facts.py     # сверка дат и реквизитов
│   └── legacy_word.py        # чтение текста Word 97–2003
├── tests/               # офлайн-тесты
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
- `hesh_parol` / `proverit_parol` — PBKDF2-SHA256 (200 000 итераций, соль), хэш хранится строкой `pbkdf2_sha256$...`.
- `novyj_token` / `hesh_token` — токен сессии (32 байта URL-safe), в БД лежит только его SHA-256.
- `ROLE_PERMS` — матрица: роль → набор прав.

**`deps.py`** — доступ.
- `current_user` — берёт токен из `Authorization: Bearer ...` (или cookie `access_token`), находит сессию, проверяет срок, возвращает пользователя; иначе `401`.
- `check_perm(user, org_id, perm)` — проверяет, что ты участник организации и у роли есть право; иначе `403`.

**`router_auth.py`** — регистрация (валидация email, длина пароля ≥ 6, уникальность), вход, выход, `/me` с организациями пользователя.

**`router_orgs.py`** — создание организации (создатель = `admin`), список своих организаций, участники: добавление по email, смена роли, удаление. Защита: нельзя убрать/удалить последнего `admin`.

**`router_docs.py`** — документы привязаны к организации (`org_id` обязателен при загрузке/списке). Права проверяются по роли. Загрузка проверяет формат (`.pdf`, `.doc`, `.docx`), размер (1 байт–15 МБ) и читаемость, затем сохраняет документ со статусом `pending`.

**`db.py`** — SQLite и миграция: если база старая (без `org_id`/`uploaded_by`), колонки добавляются на лету.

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

Чтобы проверить установленную версию FastAPI:

```powershell
.\.venv\Scripts\python.exe -m pip show fastapi
```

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

### Авторизация

| Метод | Путь | Назначение |
| --- | --- | --- |
| POST | `/api/auth/register` | регистрация: `{email, password, display_name}` → `{token, user}` |
| POST | `/api/auth/login` | вход: `{email, password}` → `{token, user}` |
| POST | `/api/auth/logout` | выход (удаляет сессию) |
| GET | `/api/auth/me` | текущий пользователь + его организации |

### Организации и роли

| Метод | Путь | Право | Назначение |
| --- | --- | --- | --- |
| POST | `/api/orgs` | — | создать организацию (`{name, inn?}`), создатель = admin |
| GET | `/api/orgs` | — | мои организации |
| GET | `/api/orgs/{id}` | членство | организация + моя роль |
| GET | `/api/orgs/{id}/members` | членство | участники |
| POST | `/api/orgs/{id}/members` | member.manage | добавить по email: `{email, role}` |
| PATCH | `/api/orgs/{id}/members/{user_id}` | member.manage | сменить роль: `{role}` |
| DELETE | `/api/orgs/{id}/members/{user_id}` | member.manage | удалить участника |

### Документы

| Метод | Путь | Право | Назначение |
| --- | --- | --- | --- |
| POST | `/api/documents/upload?org_id=&analyze=true` | document.upload | загрузка файла (multipart, поле `file`) и запуск анализа при `analyze=true` |
| GET | `/api/documents?org_id=` | document.read | список документов организации |
| GET | `/api/documents/{id}` | document.read | карточка документа |
| POST | `/api/documents/{id}/analysis` | document.update | запустить или повторить анализ сохранённого документа |
| GET | `/api/documents/{id}/report` | document.read | JSON-отчёт после завершения анализа |
| GET | `/api/documents/{id}/download` | document.read | скачать исходный файл |
| PATCH | `/api/documents/{id}/status` | document.update | сменить статус документа, для которого анализ не запрашивали |
| DELETE | `/api/documents/{id}` | document.delete | удалить документ |

## Роли и права

| Роль | Организация | Участники | Загрузка | Чтение | Статус | Удаление |
| --- | --- | --- | --- | --- | --- | --- |
| `admin`  | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `analyst`| — | — | ✓ | ✓ | ✓ | ✓ |
| `manager`| — | — | — | ✓ | ✓ | — |
| `viewer` | — | — | — | ✓ | — | — |

## Статусы документа

`pending` → `processing` → `ready` / `failed`.

- `pending` — загружен и проверен, ждёт обработки.
- `processing` — идёт извлечение текста / анализ.
- `ready` / `failed` — обработка завершена / ошибка (поле `error`).

Фоновый обработчик обновляет статус и сохраняет JSON-отчёт в SQLite. После
перезапуска незавершённые проверки получают статус `failed`, их можно повторить.

## Тесты (офлайн)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Тесты работают без сети. Для API используются временные пути через env
(`RADAR_DB`, `RADAR_UPLOADS`, `RADAR_MAX_MB`). Ответы GigaChat подменяются в тестах.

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
Для вызова используйте фрагменты, которые можно передавать GigaChat API.

## Демо через Swagger

1. В `/docs` зарегистрируйтесь или войдите через `/api/auth`, скопируйте
   поле `token` и вставьте его в окно **Authorize**.
2. Создайте организацию через `POST /api/orgs` и скопируйте её `id`.
3. В `POST /api/documents/upload` заполните `org_id`, установите
   `analyze=true` и приложите учебный PDF, DOC или DOCX. Анализ отправляет
   отобранные фрагменты в GigaChat. Обычная загрузка оставляет документ
   в `pending` без обращения к модели.
4. По `document.id` проверьте статус через `GET /api/documents/{id}`.
   Когда появится `ready`, откройте `GET /api/documents/{id}/report`.

В отчёте `document_type`, `topic` и `document_summary` описывают документ.
`dates` показывает даты из текста с привязкой к странице, абзацу или таблице.
В `document_checks` попадают совпадения, расхождения и пункты для ручной
проверки. Каждая запись включает фрагмент, на котором основан вывод.
`legal_references` показывает ссылки на законы и сверенные реквизиты для
источников, которые есть в базе.

Для профиля регламентов по обращениям клиентов отчёт дополнительно содержит
`findings` по трём требованиям статьи 30.1 закона № 395-1. Профиль выбирает
модель по содержанию. Для уже загруженного документа повторите проверку
через `POST /api/documents/{id}/analysis`.

## Ограничения

- Сканированные PDF (без текстового слоя) загружаются, но текст не извлекается — нужен OCR.
- Из DOC извлекается основной текст Word 97–2003. Переходы по ссылкам и встроенные объекты не обрабатываются.
- Хранилище — локальный диск (для продакшена — S3/MinIO).
- БД — SQLite (для продакшена — PostgreSQL).
- Фоновая обработка рассчитана на один процесс бэкенда. После сбоя её можно запустить повторно.
- Автоматическая сверка реквизитов покрывает источники, явно добавленные в базу. Для остальных отчёт показывает ссылку из документа.

## Задел на будущее

- задачи и назначение ответственных (управление устранением проблем);
- эмбеддинги для поиска и расширение нормативной базы;
- аудит действий, уведомления, планировщик мониторинга источников.
