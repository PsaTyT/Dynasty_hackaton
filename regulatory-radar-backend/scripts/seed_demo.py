# scripts/seed_demo.py — demo dannye dlya RegRadar
# Zapusk (iz kornya backend): .\.venv\Scripts\python.exe scripts\seed_demo.py
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import db, security, storage  # noqa: E402

PASSWORD = "Demo12345"
OWNER_EMAIL = "owner@regradar.demo"


def _make_user(email, name, position):
    u = {
        "id": security.novyj_id(),
        "email": email,
        "password_hash": security.hesh_parol(PASSWORD),
        "display_name": name,
        "created_at": db.sejchas_utc(),
    }
    db.create_user(u)
    db.update_user_profile(u["id"], {"position": position})
    db.mark_email_verified(u["id"])
    return u


def seed():
    db.init_db()
    storage.sozdaj_katalogi()

    if db.get_user_by_email(OWNER_EMAIL):
        print("Демо-данные уже созданы. Пароль:", PASSWORD)
        return

    owner = _make_user(OWNER_EMAIL, "Анна Директор", "Генеральный директор")
    admin = _make_user("admin@regradar.demo", "Пётр Администратор", "Администратор")
    analyst = _make_user("analyst@regradar.demo", "Иван Аналитик", "Аналитик комплаенса")
    manager = _make_user("manager@regradar.demo", "Мария Менеджер", "Руководитель процесса")
    viewer = _make_user("viewer@regradar.demo", "Олег Наблюдатель", "Наблюдатель")

    org = {
        "id": security.novyj_id(),
        "name": "Демо-Банк",
        "inn": "7700123456",
        "country": "RU",
        "industry": "Банковская деятельность",
        "site": "https://demo.regradar.local",
        "contact_email": "compliance@demo.regradar.local",
        "created_by": owner["id"],
        "created_at": db.sejchas_utc(),
    }
    db.create_org(org)
    for u, role in (
        (owner, "OWNER"),
        (admin, "ORG_ADMIN"),
        (analyst, "COMPLIANCE_MANAGER"),
        (manager, "EMPLOYEE"),
        (viewer, "VIEWER"),
    ):
        db.add_membership(u["id"], org["id"], role)
    db.set_active_org(owner["id"], org["id"])

    req1 = {
        "id": security.novyj_id(),
        "title": "Хранение документов — не менее 5 лет",
        "text": "Кредитная организация обязана хранить документы, связанные с операциями, не менее 5 лет.",
        "source_name": "Банк России",
        "source_url": "https://www.cbr.ru/",
        "category": "Хранение документов",
        "applicability": "Кредитные организации",
        "published_at": "2026-01-10",
        "effective_at": "2026-03-01",
        "status": "new",
        "source_id": None,
        "external_id": None,
        "created_by": owner["id"],
        "created_at": db.sejchas_utc(),
        "updated_at": None,
    }
    req2 = {
        "id": security.novyj_id(),
        "title": "Уведомление клиента о сбоях и инцидентах",
        "text": "Организация должна уведомлять клиента о существенных сбоях и инцидентах.",
        "source_name": "Банк России",
        "source_url": "https://www.cbr.ru/",
        "category": "Информационная безопасность",
        "applicability": "Кредитные организации",
        "published_at": "2026-02-05",
        "effective_at": "2026-04-01",
        "status": "reviewing",
        "source_id": None,
        "external_id": None,
        "created_by": owner["id"],
        "created_at": db.sejchas_utc(),
        "updated_at": None,
    }
    db.create_requirement(req1)
    db.create_requirement(req2)

    task1 = {
        "id": security.novyj_id(),
        "org_id": org["id"],
        "title": "Проверить регламент хранения документов",
        "description": "Сверить сроки хранения с требованием ЦБ.",
        "requirement_id": req1["id"],
        "analysis_id": None,
        "assignee_id": analyst["id"],
        "created_by": owner["id"],
        "due_date": "2026-12-31",
        "priority": "high",
        "status": "in_progress",
        "created_at": db.sejchas_utc(),
        "updated_at": None,
    }
    task2 = {
        "id": security.novyj_id(),
        "org_id": org["id"],
        "title": "Актуализировать процедуру уведомления клиентов",
        "description": "Добавить порядок уведомления о сбоях.",
        "requirement_id": req2["id"],
        "analysis_id": None,
        "assignee_id": manager["id"],
        "created_by": owner["id"],
        "due_date": "2027-01-15",
        "priority": "medium",
        "status": "new",
        "created_at": db.sejchas_utc(),
        "updated_at": None,
    }
    db.create_task(task1)
    db.create_task(task2)

    db.create_source(
        {
            "id": security.novyj_id(),
            "org_id": org["id"],
            "name": "Банк России — новости",
            "url": "https://www.cbr.ru/rss/",
            "category": "Общее",
            "applicability": "Кредитные организации",
            "interval_hours": 24,
            "is_active": 1,
            "created_by": owner["id"],
            "created_at": db.sejchas_utc(),
        }
    )

    # Demovyj dokument iz sample_data
    sample = ROOT / "sample_data" / "reglament.docx"
    if sample.exists():
        doc_id = storage.novyj_id()
        stored = storage.UPLOAD_DIR / f"{doc_id}.docx"
        shutil.copy2(sample, stored)
        db.insert_doc(
            {
                "id": doc_id,
                "org_id": org["id"],
                "uploaded_by": owner["id"],
                "original_name": "reglament.docx",
                "stored_name": stored.name,
                "ext": "docx",
                "size_bytes": stored.stat().st_size,
                "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "status": "pending",
                "analysis_requested": False,
                "pages_or_paras": 3,
                "error": None,
                "created_at": db.sejchas_utc(),
            }
        )

    print("Демо-данные созданы.")
    print("Организация: Демо-Банк, id =", org["id"])
    print("Пароль у всех пользователей:", PASSWORD)
    print("  owner@regradar.demo   — OWNER")
    print("  admin@regradar.demo   — ORG_ADMIN")
    print("  analyst@regradar.demo — COMPLIANCE_MANAGER")
    print("  manager@regradar.demo — EMPLOYEE")
    print("  viewer@regradar.demo  — VIEWER")


if __name__ == "__main__":
    seed()
