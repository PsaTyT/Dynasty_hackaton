# main.py — tochka vhoda FastAPI (ves-sajt / REST API)
from contextlib import asynccontextmanager

from fastapi import FastAPI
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
    if config.MONITORING_SCHEDULER:
        monitoring.start_scheduler()
    yield
    monitoring.stop_scheduler()
    storage.udali_vremennye()


app = FastAPI(title="RegRadar API", version="0.2.0", lifespan=lifespan)

# CORS — front na drugom porte/origine dolzhen moch hodit v API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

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
    return {"ok": True, "status": "alive"}


@app.get("/")
def koren():
    return {"app": "regradar", "docs": "/docs", "version": "0.2.0"}
