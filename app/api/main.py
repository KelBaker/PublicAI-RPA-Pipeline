import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query

# Garante UTF-8 no stdout: evita mojibake/erro ao logar caracteres acentuados
# em consoles Windows configurados com codepage cp1252.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from app.core.logger import get_logger
from app.database import repository
from app.database.connection import init_db
from app.services.orchestrator import executar_pipeline

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Classificador de Licitações Públicas",
    description="Coleta, classifica com IA e armazena contratações públicas do PNCP.",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/")
def health() -> dict:
    return {"status": "ok", "servico": "Classificador de Licitações Públicas"}


@app.post("/pipeline/executar")
def executar(
    dias: int = Query(1, ge=1, le=30, description="Quantos dias para trás buscar contratações"),
    modalidade: int = Query(8, description="Código da modalidade de contratação no PNCP"),
    max_paginas: int | None = Query(
        None, ge=1, description="Limita quantas páginas coletar (padrão: sem limite)"
    ),
) -> dict:
    resultado = executar_pipeline(dias=dias, codigo_modalidade=modalidade, max_paginas=max_paginas)
    if "erro" in resultado:
        # Loga o detalhe técnico completo no servidor, mas não devolve
        # hostname/stack de conexão crus para quem chamou a API.
        logger.error("Falha na coleta do PNCP: %s", resultado["erro"])
        raise HTTPException(status_code=502, detail="Falha ao consultar a fonte de dados do PNCP.")
    return resultado


@app.get("/contratacoes")
def listar_contratacoes(limite: int = Query(50, ge=1, le=200)) -> list[dict]:
    return repository.listar(limite)
