# router_docs.py — endpointy zagruzki i polucheniya dokumentov
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from . import checks, db, storage
from .config import MIME_MAP, STATUSY, UPLOAD_DIR
from .schemas import StatusIn, UploadOk

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post("/upload", response_model=UploadOk, status_code=201)
async def zagruzit_dokument(file: UploadFile = File(...)):
    imya = file.filename or ""
    content = await file.read()

    # 1) format + 2) razmer — bystrye proverki do zapisi
    try:
        ext = checks.prover_format(imya)
        checks.prover_razmer(len(content))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    # 3) chitaemost — kladyom v tmp i probuem otkryt
    tmp_path = storage.sohrani_vremennyj(content, ext)
    try:
        meta = checks.prover_chitaemost(tmp_path, ext)
    except ValueError as e:
        storage.udali_fajl(tmp_path)
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        storage.udali_fajl(tmp_path)
        raise HTTPException(status_code=500, detail=f"Oshibka chteniya: {e}")

    # 4) unikalnyj id
    doc_id = storage.novyj_id()

    # 5) sohranyaem fajl v postoyannoe hranilishe
    final_path = storage.perenes_fajl(tmp_path, doc_id, ext)

    # 6) zapis v bazu (status 7) zashit srazu)
    zapis = {
        "id": doc_id,
        "original_name": imya,
        "stored_name": final_path.name,
        "ext": ext,
        "size_bytes": len(content),
        "mime": MIME_MAP.get(ext),
        "status": "pending",
        "pages_or_paras": meta.get("pages_or_paras"),
        "error": None,
        "created_at": db.sejchas_utc(),
    }
    db.insert_doc(zapis)

    # 8) otvet frontu
    return UploadOk(document=zapis, message="Dokument zagruzhen i gotov k obrabotke")


@router.get("")
def spisok_dokumentov():
    vse = db.list_docs()
    return {"ok": True, "documents": vse, "count": len(vse)}


@router.get("/{doc_id}")
def poluchit_dokument(doc_id: str):
    doc = db.get_doc(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokument ne najden")
    return {"ok": True, "document": doc}


@router.get("/{doc_id}/download")
def skachat_dokument(doc_id: str):
    doc = db.get_doc(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokument ne najden")
    final = UPLOAD_DIR / doc["stored_name"]
    if not final.exists():
        raise HTTPException(status_code=404, detail="Fajl ne najden v hranilishe")
    return FileResponse(str(final), filename=doc["original_name"], media_type=doc["mime"])


@router.patch("/{doc_id}/status")
def obnovit_status(doc_id: str, body: StatusIn):
    if body.status not in STATUSY:
        raise HTTPException(status_code=422, detail=f"Status dolzhen byt odin iz {STATUSY}")
    if not db.get_doc(doc_id):
        raise HTTPException(status_code=404, detail="Dokument ne najden")
    db.set_status(doc_id, body.status, body.error)
    return {"ok": True, "document": db.get_doc(doc_id)}


@router.delete("/{doc_id}")
def udalit_dokument(doc_id: str):
    doc = db.get_doc(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokument ne najden")
    storage.udali_fajl(UPLOAD_DIR / doc["stored_name"])
    db.delete_doc(doc_id)
    return {"ok": True, "deleted": doc_id}
