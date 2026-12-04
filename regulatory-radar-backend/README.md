# RegRadar — Backend

REST API для веб-приложения «Регуляторный радар» (кейс Сбер 5: RegTech, мониторинг
нормативных документов, RAG).

**Это только бэкенд.** Веб-интерфейс (сайт) и AI/RAG (GigaChat 2 Pro) — зоны
фронтенд-разработчика и эксперта по внедрению ИИ; в этом репозитории их нет, кроме
точки встраивания AI (`app/ai_client.py`).

## Что входит в бэкенд

- регистрация и вход пользователя (пароли PBKDF2, сессионные токены в БД);
- регистрация организации (создатель становится `admin`);
- система ролей и прав (RBAC): `admin`, `analyst`, `manager`, `viewer`;
- документы организации (PDF/DOCX): проверки формата/размера/читаемости, хранение, БД, статусы;
- CORS и REST/JSON — рассчитано на отдельный веб-фронт.

## Чего НЕТ в бэкенде (зона ИИ и фронта)

- RAG-поиск, GigaChat 2 Pro, формирование рекомендаций — реализует эксперт по ИИ;
- извлечение текста и chunking — тоже зона ИИ;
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
│   └── ai_client.py     # ← точка встраивания AI API (заглушка, зона ИИ)
├── tests/test_api.py    # автотесты (19 шт.)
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

**`router_docs.py`** — документы привязаны к организации (`org_id` обязателен при загрузке/списке). Права проверяются по роли. Загрузка: формат (`.pdf`/`.docx`) → размер (1 байт–15 МБ) → реальная читаемость → ID → сохранение → БД → статус `pending`.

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
| POST | `/api/documents/upload?org_id=` | document.upload | загрузка файла (multipart, поле `file`) |
| GET | `/api/documents?org_id=` | document.read | список документов организации |
| GET | `/api/documents/{id}` | document.read | карточка документа |
| GET | `/api/documents/{id}/download` | document.read | скачать исходный файл |
| PATCH | `/api/documents/{id}/status` | document.update | сменить статус |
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

Следующий этап (извлечение текста, chunking, анализ) обновляет статус через
`PATCH /api/documents/{id}/status`.

## Тесты (офлайн)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

19 тестов, сеть не нужна. Используются временные пути через env (`RADAR_DB`,
`RADAR_UPLOADS`, `RADAR_MAX_MB`) — реальные данные не трогаются.

## Куда встроить API ИИ

1. **Ключ и адрес модели — в `.env`** (в корне `regulatory-radar-backend`):

```powershell
Copy-Item .env.example .env
```

```ini
AI_API_KEY=<ключ провайдера>
AI_BASE_URL=https://api.deepseek.com
AI_MODEL=deepseek-chat
```

Читаются в `app/config.py` (`AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL`).

2. **Сам вызов модели — в `app/ai_client.py`.** Там заглушка
`analyze_requirement(requirement_text, chunks)`; контракт входа/выхода — в docstring.

3. **Точка вызова из продукта — пайплайн обработки документа.** После загрузки
документ в статусе `pending`; обработчик берёт текст, режет на чанки, вызывает
`analyze_requirement` и ставит `ready`/`failed` через `PATCH /api/documents/{id}/status`.
Обработчик — отдельный модуль эксперта по ИИ (или новый router).

> Извлечение текста и chunking пока не реализованы — это задача эксперта по ИИ.

## Ограничения

- Сканированные PDF (без текстового слоя) загружаются, но текст не извлекается — нужен OCR.
- Хранилище — локальный диск (для продакшена — S3/MinIO).
- БД — SQLite (для продакшена — PostgreSQL).
- Нет фоновой очереди: обработка документов — следующий этап.

## Задел на будущее

- задачи и назначение ответственных (управление устранением проблем);
- RAG + GigaChat 2 Pro;
- аудит действий, уведомления, планировщик мониторинга источников.
