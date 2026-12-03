# Регуляторный радар — Backend

Серверная часть проекта «Регуляторный радар» (кейс Сбер 5: RegTech, мониторинг
нормативных документов, RAG).

Реализовано: загрузка и получение документов, проверки файлов, хранение, база, статусы.

## Участники и зоны ответственности

| Роль | Зона ответственности |
| --- | --- |
| Backend-разработчик | этот репозиторий: API, проверки, хранение, БД, статусы |
| Frontend-разработчик | мобильное приложение: экран документов, загрузка файла, отображение статусов |
| Эксперт по внедрению ИИ | извлечение текста, chunking, анализ требований, подключение LLM/RAG (см. «Куда встроить API ИИ») |

## Структура репозитория

```text
regulatory-radar-backend/
├── app/
│   ├── main.py          # точка входа FastAPI, CORS, старт/стоп
│   ├── router_docs.py   # эндпоинты документов
│   ├── checks.py        # проверки формата / размера / читаемости
│   ├── db.py            # SQLite: документы и статусы
│   ├── storage.py       # файлы в uploads/
│   ├── config.py        # настройки, лимиты, env (в т.ч. AI_*)
│   ├── schemas.py       # модели ответов API
│   └── ai_client.py     # ← точка встраивания AI API (заглушка)
├── tests/test_api.py    # автотесты (11 шт.)
├── scripts/make_samples.py  # генерация демо-файлов
├── uploads/             # загруженные файлы (создаётся автоматически, в git не идёт)
├── radar.db             # база (создаётся автоматически, в git не идёт)
├── requirements.txt     # зависимости
├── .env.example         # шаблон переменных окружения (ключ AI)
└── run.py               # запуск сервера
```

## Запуск локально

Требуется Python 3.12+.

```powershell
cd regulatory-radar-backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Поднятие сервера

```powershell
python run.py
```

- Swagger (ручная загрузка и проверка): <http://127.0.0.1:8000/docs>
- Health-check: `GET /health`
- Сервер слушает `0.0.0.0:8000` — доступен и с телефона в той же Wi-Fi.

Base URL для клиента:

| Клиент | Base URL |
| --- | --- |
| Android-эмулятор | `http://10.0.2.2:8000` |
| iOS-симулятор | `http://127.0.0.1:8000` |
| Телефон в той же Wi-Fi | `http://<IPv4 компьютера>:8000` |

При первом запуске Windows Firewall запросит доступ — разрешить.

## API

| Метод | Путь | Назначение |
| --- | --- | --- |
| POST | `/api/documents/upload` | загрузка файла (`multipart/form-data`, поле `file`) |
| GET | `/api/documents` | список документов |
| GET | `/api/documents/{id}` | документ по ID |
| GET | `/api/documents/{id}/download` | скачать исходный файл |
| PATCH | `/api/documents/{id}/status` | сменить статус |
| DELETE | `/api/documents/{id}` | удалить документ |

Статусы: `pending → processing → ready / failed`.

Проверки при загрузке: формат только `.pdf`/`.docx`; размер 1 байт — 15 МБ (`RADAR_MAX_MB`);
реальная читаемость файла; иначе `422`.

## Тесты (офлайн)

```powershell
python -m pytest -q
```

Сеть не нужна. Тесты используют временные пути (`RADAR_DB`, `RADAR_UPLOADS`, `RADAR_MAX_MB`)
и не трогают реальные данные.

## Куда встроить API ИИ

**1. Ключ и адрес модели — в `.env`** в корне `regulatory-radar-backend`:

```powershell
Copy-Item .env.example .env
```

Заполнить:

```ini
AI_API_KEY=<ключ провайдера>
AI_BASE_URL=https://api.deepseek.com
AI_MODEL=deepseek-chat
```

Переменные читаются в `app/config.py` (`AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL`).

**2. Сам вызов модели — в `app/ai_client.py`.** Там заглушка
`analyze_requirement(requirement_text, chunks)`. Эксперт по ИИ реализует её
(вызов LLM + RAG-поиск). Контракт входа/выхода — в docstring функции.

**3. Точка вызова из продукта — пайплайн обработки документа.** После загрузки
документ в статусе `pending`. Обработчик берёт текст документа, режет на чанки,
вызывает `analyze_requirement`, затем ставит `ready`/`failed` через
`PATCH /api/documents/{id}/status`. Обработчик — отдельный модуль эксперта по ИИ
(или новый router).

> Извлечение текста и chunking пока не реализованы — это задача эксперта по ИИ.

## Ограничения

- Сканированные PDF (без текстового слоя) загружаются, но текст не извлекается — нужен OCR.
- Хранилище — локальный диск; для продакшена — S3/MinIO.
- БД — SQLite; для продакшена — PostgreSQL.
