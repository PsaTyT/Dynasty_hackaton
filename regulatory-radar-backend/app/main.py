# main.py — tochka vhoda FastAPI
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import db, storage
from .router_docs import router as docs_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # pri starte gotovim katalogi i bazu
    storage.sozdaj_katalogi()
    db.init_db()
    yield
    storage.udali_vremennye()


app = FastAPI(title="Regulyatornyj Radar API", version="0.1.0", lifespan=lifespan)

# CORS — chtoby front na drugom porte mog hodit
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(docs_router)


@app.get("/health")
def health():
    return {"ok": True, "status": "alive"}


@app.get("/")
def koren():
    return {"app": "regulyatornyj-radar", "docs": "/docs"}
