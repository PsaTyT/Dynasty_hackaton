# main.py — tochka vhoda FastAPI (ves-sajt / REST API)
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import db, storage
from .router_auth import router as auth_router
from .router_docs import router as docs_router
from .router_orgs import router as orgs_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # pri starte gotovim katalogi, bazu i chistim prosrochennye sessii
    storage.sozdaj_katalogi()
    db.init_db()
    db.interrupt_analyses()
    db.delete_expired_sessions()
    yield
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


@app.get("/health")
def health():
    return {"ok": True, "status": "alive"}


@app.get("/")
def koren():
    return {"app": "regradar", "docs": "/docs", "version": "0.2.0"}
