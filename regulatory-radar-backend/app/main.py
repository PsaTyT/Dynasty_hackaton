# main.py — tochka vhoda FastAPI (ves-sajt / REST API)
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from . import config, db, monitoring, storage
from .norm_review import register_norm_catalog
from .router_auth import router as auth_router
from .router_docs import router as docs_router
from .router_invitations import router as invitations_router
from .router_notifications import router as notifications_router
from .router_orgs import router as orgs_router
from .router_reports import router as reports_router
from .router_requirements import router as requirements_router
from .router_sources import router as sources_router
from .router_tasks import router as tasks_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # pri starte gotovim katalogi, bazu i chistim prosrochennye sessii
    storage.sozdaj_katalogi()
    db.init_db()
    register_norm_catalog()
    monitoring.register_official_sources()
    db.interrupt_analyses()
    db.delete_expired_sessions()
    db.cleanup_expired()
    if config.MONITORING_SCHEDULER:
        monitoring.start_scheduler()
    yield
    monitoring.stop_scheduler()
    storage.udali_vremennye()


app = FastAPI(title="RegRadar API", version="0.2.0", lifespan=lifespan)

# CORS — front na drugom porte/origine dolzhen moch hodit v API.
# Spisok originov zadayotsya cherez RADAR_CORS_ORIGINS (po umolchaniyu "*" dlya razrabotki).
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers(request, call_next):
    otvet = await call_next(request)
    otvet.headers.setdefault("X-Content-Type-Options", "nosniff")
    otvet.headers.setdefault("X-Frame-Options", "DENY")
    otvet.headers.setdefault("Referrer-Policy", "no-referrer")
    otvet.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    otvet.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if request.url.scheme == "https":
        otvet.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if request.url.path.startswith("/api/"):
        otvet.headers.setdefault("Cache-Control", "no-store")
    return otvet

app.include_router(auth_router)
app.include_router(orgs_router)
app.include_router(docs_router)
app.include_router(requirements_router)
app.include_router(sources_router)
app.include_router(tasks_router)
app.include_router(reports_router)
app.include_router(invitations_router)
app.include_router(notifications_router)


@app.get("/health")
def health():
    try:
        db_ok = db.ping()
    except Exception:
        db_ok = False
    if not db_ok:
        raise HTTPException(status_code=503, detail="Database unavailable")
    return {"ok": True, "status": "alive", "db": "ok", "version": "0.3.0"}


@app.get("/")
def koren():
    return {"app": "regradar", "docs": "/docs", "version": "0.2.0"}
