# router_docs.py — dokumenty organizacii: zagruzka, poluchenie, status
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from . import checks, db, storage
from .config import MIME_MAP, STATUSY, UPLOAD_DIR
from .deps import check_perm, current_user
from .schemas import DocOut, StatusIn, UploadOk

router = APIRouter(prefix="/api/documents", tags=["documents"])


def _dokument_i_dostup(doc_id: str, user: dict, perm: str) -> dict:
    doc = db.get_doc(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Dokument ne najden")
    if not doc.get("org_id"):
        raise HTTPException(status_code=403, detail="Dokument ne privyazan k organizacii")
    check_perm(user, doc["org_id"], perm)
    return doc


@router.post("/upload", response_model=UploadOk, status_code=201)
async def zagruzit_dokument(
    file: UploadFile = File(...),
    org_id: str = Query(..., description="ID organizacii"),
    user: dict = Depends(current_user),
):
    check_perm(user, org_id, "document.upload")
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
        "pages_or_paras": meta.get("pages_or_paras"),
        "error": None,
        "created_at": db.sejchas_utc(),
    }
    db.insert_doc(zapis)
    return UploadOk(document=DocOut(**zapis), message="Dokument zagruzhen i gotov k obrabotke")


@router.get("", response_model=list[DocOut])
def spisok_dokumentov(org_id: str = Query(...), user: dict = Depends(current_user)):
    check_perm(user, org_id, "document.read")
    return [DocOut(**d) for d in db.list_docs(org_id)]


@router.get("/{doc_id}", response_model=DocOut)
def poluchit_dokument(doc_id: str, user: dict = Depends(current_user)):
    doc = _dokument_i_dostup(doc_id, user, "document.read")
    return DocOut(**doc)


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
    db.set_status(doc_id, body.status, body.error)
    return DocOut(**db.get_doc(doc_id))


@router.delete("/{doc_id}")
def udalit_dokument(doc_id: str, user: dict = Depends(current_user)):
    doc = _dokument_i_dostup(doc_id, user, "document.delete")
    storage.udali_fajl(UPLOAD_DIR / doc["stored_name"])
    db.delete_doc(doc_id)
    return {"ok": True, "deleted": doc_id}
