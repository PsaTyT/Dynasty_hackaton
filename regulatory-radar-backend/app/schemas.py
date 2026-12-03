# schemas.py — modeli otvetov dlya fronta (OpenAPI)
from typing import Optional

from pydantic import BaseModel


class DocOut(BaseModel):
    id: str
    original_name: str
    ext: str
    size_bytes: int
    mime: Optional[str] = None
    status: str
    pages_or_paras: Optional[int] = None
    error: Optional[str] = None
    created_at: str


class UploadOk(BaseModel):
    ok: bool = True
    document: DocOut
    message: str


class StatusIn(BaseModel):
    status: str
    error: Optional[str] = None
