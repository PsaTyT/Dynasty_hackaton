# router_docs.py — dokumenty organizacii: zagruzka, poluchenie, status
import json

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response

from . import ai_client, checks, db, pdf_report, storage
from .config import MIME_MAP, STATUSY, UPLOAD_DIR
from .deps import check_doc_perm, check_perm, current_user, mozhet_chitat_dokument
from .document_analysis import analyze_document
from .schemas import (
    AccessLevelIn,
    DocOut,
    DocumentAccessIn,
    DocumentAccessOut,
    DocumentReport,
    StatusIn,
    UploadOk,
)
router = APIRouter(prefix="/api/documents", tags=["documents"])


def _dokument_i_dostup(doc_id: str, user: dict, perm: str) -> dict:
    doc = db.get_doc(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokument ne najden")
    if not doc.get("org_id"):
        raise HTTPException(status_code=403, detail="Dokument ne privyazan k organizacii")
    m = check_doc_perm(user, doc, perm)
    if not mozhet_chitat_dokument(user, doc, m):
        raise HTTPException(status_code=403, detail="Net dostupa k etomu dokumentu")
    # TZ: obrascheniya k osobo ogranichennym materialam fiksiruem v zhurnale
    if perm == "document.read" and doc.get("access_level") == "restricted":
        db.add_audit(
            doc["org_id"],
            user["id"],
            "document.read_restricted",
            "document",
            doc_id,
            None,
        )
    return doc


@router.post("/upload", response_model=UploadOk, status_code=201)
async def zagruzit_dokument(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    org_id: str = Query(..., description="ID organizacii"),
    analyze: bool = Query(
        False,
        description="Определить тему и проверить документ. Фрагменты текста передаются в GigaChat.",
    ),
    user: dict = Depends(current_user),
):
    check_perm(user, org_id, "document.upload")
    if analyze and not ai_client.ai_gotov():
        raise HTTPException(status_code=503, detail="GigaChat ещё не настроен.")
    imya = file.filename or ""
    content = await file.read()

    # 1) format + 2) razmer
    try:
        ext = checks.prover_format(imya)
        checks.prover_razmer(len(content))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    # 3) chitaemost
    tmp_path = storage.sohrani_vremennyj(content, ext)
    try:
        meta = checks.prover_chitaemost(tmp_path, ext)
    except ValueError as e:
        storage.udali_fajl(tmp_path)
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        storage.udali_fajl(tmp_path)
        raise HTTPException(status_code=500, detail=f"Oshibka chteniya: {e}")

    # 4) id, 5) hranenie
    doc_id = storage.novyj_id()
    final_path = storage.perenes_fajl(tmp_path, doc_id, ext)

    # 6) baza, 7) status pending
    zapis = {
        "id": doc_id,
        "org_id": org_id,
        "uploaded_by": user["id"],
        "original_name": imya,
        "stored_name": final_path.name,
        "ext": ext,
        "size_bytes": len(content),
        "mime": MIME_MAP.get(ext),
        "status": "pending",
        "analysis_requested": analyze,
        "pages_or_paras": meta.get("pages_or_paras"),
        "error": None,
        "created_at": db.sejchas_utc(),
    }
    try:
        db.insert_doc(zapis)
    except Exception:
        storage.udali_fajl(final_path)
        raise
    db.add_audit(org_id, user["id"], "document.upload", "document", doc_id, {"name": imya})
    if analyze:
        background_tasks.add_task(analyze_document, doc_id)
        return UploadOk(document=DocOut(**zapis), message="Документ загружен. Анализ поставлен в очередь.")
    return UploadOk(document=DocOut(**zapis), message="Dokument zagruzhen i gotov k obrabotke")


@router.get("", response_model=list[DocOut])
def spisok_dokumentov(
    org_id: str = Query(...),
    status: str | None = Query(None),
    q: str | None = Query(None, description="Поиск по имени файла"),
    ext: str | None = Query(None, description="Расширение: pdf, doc, docx"),
    uploaded_by: str | None = Query(None, description="ID автора загрузки"),
    limit: int | None = Query(None, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: dict = Depends(current_user),
):
    m = check_perm(user, org_id, "document.read")
    dokumenty = db.list_docs(
        org_id,
        status=status,
        limit=limit,
        offset=offset,
        q=q,
        ext=ext,
        uploaded_by=uploaded_by,
    )
    return [DocOut(**d) for d in dokumenty if mozhet_chitat_dokument(user, d, m)]


@router.get("/{doc_id}", response_model=DocOut)
def poluchit_dokument(doc_id: str, user: dict = Depends(current_user)):
    doc = _dokument_i_dostup(doc_id, user, "document.read")
    return DocOut(**doc)


@router.post("/{doc_id}/analysis", response_model=DocOut, status_code=202)
def zapustit_analiz(doc_id: str, background_tasks: BackgroundTasks, user: dict = Depends(current_user)):
    """Запустить анализ сохранённого документа с передачей фрагментов в GigaChat."""
    _dokument_i_dostup(doc_id, user, "document.update")
    if not ai_client.ai_gotov():
        raise HTTPException(status_code=503, detail="GigaChat ещё не настроен.")
    doc = db.queue_analysis(doc_id)
    if doc is None:
        raise HTTPException(status_code=409, detail="Анализ уже запущен.")
    db.add_audit(doc["org_id"], user["id"], "document.analysis", "document", doc_id, None)
    background_tasks.add_task(analyze_document, doc_id)
    return DocOut(**doc)


@router.get("/{doc_id}/report", response_model=DocumentReport)
def poluchit_otchet(doc_id: str, user: dict = Depends(current_user)):
    doc = _dokument_i_dostup(doc_id, user, "document.read")
    if not doc["analysis_requested"]:
        raise HTTPException(status_code=404, detail="Анализ документа ещё не запрашивали.")
    if doc["status"] != "ready":
        raise HTTPException(
            status_code=409,
            detail={"status": doc["status"], "message": doc["error"] or "Отчёт ещё формируется."},
        )
    return DocumentReport.model_validate_json(doc["analysis_report"])


@router.get("/{doc_id}/report.pdf")
def otchet_pdf(doc_id: str, user: dict = Depends(current_user)):
    doc = _dokument_i_dostup(doc_id, user, "document.read")
    if not doc["analysis_requested"]:
        raise HTTPException(status_code=404, detail="Анализ документа ещё не запрашивали.")
    if doc["status"] != "ready":
        raise HTTPException(status_code=409, detail="Отчёт ещё не готов.")
    try:
        report = json.loads(doc["analysis_report"] or "{}")
        content = pdf_report.build_document_report_pdf(doc, report)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"PDF export unavailable: {e}")
    filename = f"regradar_document_{doc_id}.pdf"
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )



@router.get("/{doc_id}/download")
def skachat_dokument(doc_id: str, user: dict = Depends(current_user)):
    doc = _dokument_i_dostup(doc_id, user, "document.read")
    final = UPLOAD_DIR / doc["stored_name"]
    if not final.exists():
        raise HTTPException(status_code=404, detail="Fajl ne najden v hranilishe")
    return FileResponse(str(final), filename=doc["original_name"], media_type=doc["mime"])


@router.patch("/{doc_id}/status", response_model=DocOut)
def obnovit_status(doc_id: str, body: StatusIn, user: dict = Depends(current_user)):
    _dokument_i_dostup(doc_id, user, "document.update")
    if body.status not in STATUSY:
        raise HTTPException(status_code=422, detail=f"Status dolzhen byt odin iz {STATUSY}")
    doc = db.set_status(doc_id, body.status, body.error)
    if doc is None:
        raise HTTPException(status_code=409, detail="Статус этого документа обновляет обработчик анализа.")
    db.add_audit(doc["org_id"], user["id"], "document.status", "document", doc_id, {"status": body.status})
    return DocOut(**doc)


@router.delete("/{doc_id}")
def udalit_dokument(doc_id: str, user: dict = Depends(current_user)):
    doc = _dokument_i_dostup(doc_id, user, "document.delete")
    db.add_audit(doc["org_id"], user["id"], "document.delete", "document", doc_id, {"name": doc["original_name"]})
    storage.udali_fajl(UPLOAD_DIR / doc["stored_name"])
    db.delete_doc(doc_id)
    return {"ok": True, "deleted": doc_id}


@router.patch("/{doc_id}/access-level", response_model=DocOut)
def izmenit_uroven_dostupa(doc_id: str, body: AccessLevelIn, user: dict = Depends(current_user)):
    doc = db.get_doc(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokument ne najden")
    check_perm(user, doc["org_id"], "document.acl")
    db.set_document_access_level(doc_id, body.access_level)
    db.add_audit(
        doc["org_id"],
        user["id"],
        "document.acl_level",
        "document",
        doc_id,
        {"access_level": body.access_level},
    )
    return DocOut(**db.get_doc(doc_id))


@router.get("/{doc_id}/access", response_model=list[DocumentAccessOut])
def spisok_dostupa(doc_id: str, user: dict = Depends(current_user)):
    doc = db.get_doc(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokument ne najden")
    check_perm(user, doc["org_id"], "document.acl")
    return [DocumentAccessOut(**r) for r in db.list_document_access(doc_id)]


@router.post("/{doc_id}/access", response_model=DocumentAccessOut, status_code=201)
def vydat_dostup(doc_id: str, body: DocumentAccessIn, user: dict = Depends(current_user)):
    doc = db.get_doc(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokument ne najden")
    check_perm(user, doc["org_id"], "document.acl")
    if not db.get_user(body.user_id):
        raise HTTPException(status_code=422, detail="Polzovatel ne najden")
    if not db.get_membership(body.user_id, doc["org_id"]):
        raise HTTPException(status_code=422, detail="Polzovatel ne uchastnik organizacii")

    db.add_document_access(doc_id, body.user_id, user["id"])
    db.add_audit(
        doc["org_id"],
        user["id"],
        "document.acl_grant",
        "document",
        doc_id,
        {"user_id": body.user_id},
    )
    row = next((r for r in db.list_document_access(doc_id) if r["user_id"] == body.user_id), None)
    return DocumentAccessOut(**row)


@router.delete("/{doc_id}/access/{user_id}")
def otobrat_dostup(doc_id: str, user_id: str, user: dict = Depends(current_user)):
    doc = db.get_doc(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokument ne najden")
    check_perm(user, doc["org_id"], "document.acl")
    db.remove_document_access(doc_id, user_id)
    db.add_audit(
        doc["org_id"],
        user["id"],
        "document.acl_revoke",
        "document",
        doc_id,
        {"user_id": user_id},
    )
    return {"ok": True, "removed": user_id}
