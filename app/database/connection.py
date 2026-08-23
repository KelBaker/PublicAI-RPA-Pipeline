from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session

from app.core.config import DATABASE_URL


class Base(DeclarativeBase):
    pass


def _garantir_diretorio_sqlite(url: str) -> None:
    """Cria o diretório do arquivo de banco, quando a URL aponta para um SQLite local."""
    if url.startswith("sqlite:///"):
        caminho = Path(url.replace("sqlite:///", "", 1))
        caminho.parent.mkdir(parents=True, exist_ok=True)


_garantir_diretorio_sqlite(DATABASE_URL)
engine = create_engine(DATABASE_URL, future=True)


def init_db() -> None:
    """Cria as tabelas no banco, caso ainda não existam."""
    from app.database import repository  # noqa: F401 - registra os modelos em Base.metadata

    Base.metadata.create_all(engine)


def get_session() -> Session:
    return Session(engine)
