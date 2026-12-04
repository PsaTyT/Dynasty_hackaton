# RegRadar — Регуляторный радар

Интеллектуальная веб-платформа для мониторинга нормативных изменений, анализа их
влияния на деятельность организации и управления нормативными рисками.
Кейс Сбер 5 (RegTech, мониторинг нормативных документов, RAG).

## Структура репозитория

| Папка | Что это | Кто отвечает |
| --- | --- | --- |
| [`regulatory-radar-backend/`](regulatory-radar-backend) | REST API: пользователи, организации, роли, документы | Backend-разработчик |
| `frontend/` *(будет)* | веб-интерфейс (сайт) | Frontend-разработчик |
| `ai/` *(будет)* | RAG, GigaChat 2 Pro, анализ требований | Эксперт по внедрению ИИ |

Подробная документация бэкенда: [`regulatory-radar-backend/README.md`](regulatory-radar-backend/README.md).

## Что уже реализовано (бэкенд, минимум к предзащите)

- регистрация и вход пользователя (PBKDF2 + сессионные токены);
- регистрация организации (создатель — администратор);
- система ролей и прав: `admin`, `analyst`, `manager`, `viewer`;
- загрузка и получение документов организации (PDF, DOCX): проверки, хранение, БД, статусы;
- точка встраивания AI (`app/ai_client.py`).

## Быстрый старт

```powershell
cd regulatory-radar-backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

Swagger: <http://127.0.0.1:8000/docs>

## Технологии

- Python 3.12, FastAPI, Uvicorn;
- SQLite (stdlib `sqlite3`);
- PBKDF2 (stdlib `hashlib`) для паролей, `secrets` для токенов;
- pypdf, python-docx — чтение PDF/DOCX.

## Дорожная карта (задел)

- задачи и назначение ответственных (управление устранением проблем);
- RAG-поиск по внутренним документам + GigaChat 2 Pro;
- PostgreSQL, S3/MinIO, фоновая очередь обработки документов.
