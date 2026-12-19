# RegRadar — Регуляторный радар

Интеллектуальная веб-платформа для мониторинга нормативных изменений, анализа их
влияния на деятельность организации и управления нормативными рисками.
Кейс Сбер 5 (RegTech, мониторинг нормативных документов, RAG).

## Структура репозитория

| Папка | Что это | Кто отвечает |
| --- | --- | --- |
| [`regulatory-radar-backend/`](regulatory-radar-backend) | REST API: пользователи, организации, роли, документы, мониторинг, требования, задачи, отчёты, GigaChat-анализ | Backend-разработчик + эксперт по ИИ |
| [`frontend/`](frontend) | веб-интерфейс (React + TypeScript + Vite) | Frontend-разработчик |

Подробная документация бэкенда: [`regulatory-radar-backend/README.md`](regulatory-radar-backend/README.md).

## Что уже реализовано

**Бэкенд (`regulatory-radar-backend/`):**
- регистрация и вход, сессии, профиль, смена пароля;
- подтверждение email, сброс пароля, приглашения по токену (письма через SMTP или `outbox.log`);
- организации: поля компании, участники, роли; создатель — `OWNER`;
- права, 5 ролей из ТЗ: `OWNER`, `ORG_ADMIN`, `COMPLIANCE_MANAGER`, `EMPLOYEE`, `VIEWER`;
- документы организации (PDF, DOC, DOCX): проверки, хранение, БД, статусы;
- GigaChat-анализ документа и JSON-отчёт;
- OCR сканированных PDF (Tesseract), официальные публикации, сверка с источником и редакциями, влияние публикаций на документы;
- мониторинг источников: RSS/Atom/JSON/HTML, расписание, backoff, ручная проверка, дедупликация;
- нормативные требования: CRUD, поиск и фильтры по статусу/категории/датам/применимости;
- задачи (план действий): ответственный, срок, приоритет, статусы;
- отчёты: сводка, документы, риски, распределение задач, требования за период (JSON и PDF), PDF по документу;
- ACL документов (`restricted`), выдача и отзыв доступа, аудит чтения ограниченных документов;
- дашборд главной страницы, фильтры документов (поиск, тип, автор), статистика участников;
- профиль: должность, смена email, настройки уведомлений, активная организация;
- безопасность: лимиты попыток входа, парольная политика, security-заголовки, CORS-whitelist, управление сессиями;
- уведомления (включая готовность анализа и новые публикации), журнал аудита.

**Фронтенд (`frontend/`):**
- экраны «Обзор», «Документы», «Команда», «Профиль»; роли, загрузка документов, запуск анализа и просмотр отчёта.

## Быстрый старт

```powershell
cd regulatory-radar-backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

Swagger: <http://127.0.0.1:8000/docs>

Демо-данные (организация «Демо-Банк», пользователи с паролем `Demo12345`):

```powershell
cd regulatory-radar-backend
.\.venv\Scripts\python.exe scripts\seed_demo.py
```

Docker (из корня репозитория):

```powershell
docker compose up --build
```

Инфраструктура: SQLite WAL или PostgreSQL (опционально, через `DATABASE_URL`), healthcheck
с проверкой БД, non-root Docker-образ, CI на SQLite и PostgreSQL
(`.github/workflows/backend-tests.yml`), пример HTTPS reverse-proxy
[`deploy/nginx.conf.example`](deploy/nginx.conf.example), бэкап
`regulatory-radar-backend/scripts/backup_db.py`. С PostgreSQL:
`docker compose -f docker-compose.yml -f docker-compose.postgres.yml up --build`.

Фронтенд:

```powershell
cd frontend
npm install
Copy-Item .env.example .env
npm run dev
```

## Технологии

- Python 3.12, FastAPI, Uvicorn;
- SQLite (stdlib `sqlite3`) или PostgreSQL (опционально, `psycopg`);
- PBKDF2 (stdlib `hashlib`) для паролей, `secrets` для токенов;
- pypdf, python-docx, olefile — чтение PDF/DOC/DOCX;
- reportlab — экспорт отчётов в PDF;
- httpx — загрузка RSS/Atom/JSON-источников;
- GigaChat 2 Pro — анализ документов;
- React + TypeScript + Vite — фронтенд.

## Дорожная карта (задел)

- RAG/эмбеддинги для поиска по внутренним документам;
- классификация публикаций и расширение нормативной базы;
- OCR, S3/MinIO, фоновая очередь задач;
- полноценный HTML-скрейпинг и 5-ролевая матрица из ТЗ.
