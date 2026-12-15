# router_tasks.py — zadachi (plan dejstvij)
from fastapi import APIRouter, Depends, HTTPException, Query

from . import db, security
from .deps import check_perm, current_user
from .schemas import TaskIn, TaskOut, TaskUpdate
from .security import ROLE_PERMS

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def _mozhet_upravlyat(role: str) -> bool:
    return "task.manage" in ROLE_PERMS.get(role, set())


def _dostup_k_zadache(task_id: str, user: dict):
    task = db.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Zadacha ne najdena")
    m = check_perm(user, task["org_id"], "task.read")
    can_manage = _mozhet_upravlyat(m["role"])
    if not can_manage and task.get("assignee_id") != user["id"]:
        raise HTTPException(status_code=403, detail="Zadacha dostupna tolko ispolnitelyu")
    return task, m, can_manage


@router.post("", response_model=TaskOut, status_code=201)
def sozdat_zadachu(body: TaskIn, org_id: str = Query(...), user: dict = Depends(current_user)):
    check_perm(user, org_id, "task.manage")
    titul = (body.title or "").strip()
    if len(titul) < 2:
        raise HTTPException(status_code=422, detail="Nazvanie zadachi slishkom korotkoe")
    if body.assignee_id and not db.get_membership(body.assignee_id, org_id):
        raise HTTPException(status_code=422, detail="Ispolnitel ne uchastnik organizacii")

    task = {
        "id": security.novyj_id(),
        "org_id": org_id,
        "title": titul,
        "description": body.description,
        "requirement_id": body.requirement_id,
        "analysis_id": body.analysis_id,
        "assignee_id": body.assignee_id,
        "created_by": user["id"],
        "due_date": body.due_date,
        "priority": body.priority,
        "status": body.status,
        "created_at": db.sejchas_utc(),
        "updated_at": None,
    }
    db.create_task(task)
    if task["assignee_id"]:
        db.add_notification(
            task["assignee_id"],
            org_id,
            "Вам назначена задача",
            f"{titul}. Срок: {task['due_date'] or 'не указан'}",
            "task_assigned",
        )
    db.add_audit(org_id, user["id"], "task.create", "task", task["id"], {"title": titul})
    return TaskOut(**db.get_task(task["id"]))


@router.get("", response_model=list[TaskOut])
def spisok_zadach(
    org_id: str = Query(...),
    status: str | None = Query(None),
    assignee_id: str | None = Query(None),
    limit: int | None = Query(None, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: dict = Depends(current_user),
):
    m = check_perm(user, org_id, "task.read")
    if not _mozhet_upravlyat(m["role"]):
        # obychnyj sotrudnik vidit tolko svoi zadachi
        assignee_id = user["id"]
    return [
        TaskOut(**t)
        for t in db.list_tasks(
            org_id, status=status, assignee_id=assignee_id, limit=limit, offset=offset
        )
    ]


@router.get("/{task_id}", response_model=TaskOut)
def poluchit_zadachu(task_id: str, user: dict = Depends(current_user)):
    task, _, _ = _dostup_k_zadache(task_id, user)
    return TaskOut(**task)


@router.patch("/{task_id}", response_model=TaskOut)
def obnovit_zadachu(task_id: str, body: TaskUpdate, user: dict = Depends(current_user)):
    task, m, can_manage = _dostup_k_zadache(task_id, user)
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        return TaskOut(**task)

    if not can_manage:
        # ispolnitel menyaet tolko status svoej zadachi
        if "task.update_own" not in ROLE_PERMS.get(m["role"], set()):
            raise HTTPException(status_code=403, detail="Nedostatochno prav: task.manage")
        if set(fields) - {"status"}:
            raise HTTPException(status_code=403, detail="Ispolnitel mozhet menyat tolko status")
    else:
        if "assignee_id" in fields and fields["assignee_id"] and not db.get_membership(
            fields["assignee_id"], task["org_id"]
        ):
            raise HTTPException(status_code=422, detail="Ispolnitel ne uchastnik organizacii")

    fields["updated_at"] = db.sejchas_utc()
    db.update_task(task_id, fields)

    if fields.get("assignee_id") and fields["assignee_id"] != task.get("assignee_id"):
        db.add_notification(
            fields["assignee_id"],
            task["org_id"],
            "Вам назначена задача",
            task["title"],
            "task_assigned",
        )
    db.add_audit(
        task["org_id"],
        user["id"],
        "task.update",
        "task",
        task_id,
        {"fields": sorted(fields)},
    )
    return TaskOut(**db.get_task(task_id))


@router.delete("/{task_id}")
def udalit_zadachu(task_id: str, user: dict = Depends(current_user)):
    task, _, can_manage = _dostup_k_zadache(task_id, user)
    if not can_manage:
        raise HTTPException(status_code=403, detail="Nedostatochno prav: task.manage")
    db.delete_task(task_id)
    db.add_audit(task["org_id"], user["id"], "task.delete", "task", task_id, {"title": task["title"]})
    return {"ok": True, "deleted": task_id}
