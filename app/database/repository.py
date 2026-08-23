from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Float, String, Text, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Mapped, mapped_column

from app.core.logger import get_logger
from app.database.connection import Base, get_session

logger = get_logger(__name__)

# Larguras de coluna expostas como constantes (não só como número mágico no
# schema) para quem monta o dicionário a salvar truncar o valor antes de
# inserir - no SQLite (usado em dev/testes) estourar isso não dá erro, mas
# em Postgres (recomendado para produção) vira `DataError` não tratado.
NUMERO_CONTROLE_MAX_LEN = 64
ORGAO_MAX_LEN = 255
DATA_PUBLICACAO_MAX_LEN = 32
CATEGORIA_MAX_LEN = 64
RISCO_MAX_LEN = 16

CLASSIFICACAO_PENDENTE = "unclassified"


class ContratacaoEnriquecida(Base):
    __tablename__ = "contratacoes_enriquecidas"

    id: Mapped[int] = mapped_column(primary_key=True)
    numero_controle_pncp: Mapped[str] = mapped_column(
        String(NUMERO_CONTROLE_MAX_LEN), unique=True, index=True
    )
    orgao: Mapped[str] = mapped_column(String(ORGAO_MAX_LEN))
    objeto_compra: Mapped[str] = mapped_column(Text)
    valor_estimado: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    data_publicacao: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    categoria: Mapped[str] = mapped_column(String(CATEGORIA_MAX_LEN))
    resumo: Mapped[str] = mapped_column(Text)
    risco: Mapped[str] = mapped_column(String(RISCO_MAX_LEN))
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


def status(numero_controle_pncp: str) -> str:
    """Estado de uma contratação no banco, usado para decidir o que fazer com ela:

    - "ausente": nunca foi salva - segue para o fluxo normal de inserção.
    - "pendente": já foi salva, mas com a classificação de fallback
      (`unclassified`/`UNKNOWN`) de uma falha anterior do LLM - vale tentar
      classificar de novo em vez de pular para sempre.
    - "classificado": já foi salva com uma classificação real - pular.
    """
    with get_session() as session:
        categoria = session.scalar(
            select(ContratacaoEnriquecida.categoria).where(
                ContratacaoEnriquecida.numero_controle_pncp == numero_controle_pncp
            )
        )
    if categoria is None:
        return "ausente"
    return "pendente" if categoria == CLASSIFICACAO_PENDENTE else "classificado"


def existe(numero_controle_pncp: str) -> bool:
    """Checagem simples de existência (independente do estado de classificação)."""
    return status(numero_controle_pncp) != "ausente"


def salvar(contratacao: dict) -> str:
    """Insere uma contratação enriquecida, ignorando duplicatas pelo número de controle PNCP.

    Retorna:
    - "inserido": novo registro salvo com sucesso.
    - "duplicata": esse número de controle já existia (constraint `unique`).
    - "erro": a inserção falhou por outro motivo (ex.: valor maior que o
      limite de uma coluna em Postgres) - o erro é logado, não propagado, mas
      **não é o mesmo caso que duplicata**: aqui o dado nunca foi persistido.
      Quem chama deve tratar isso de forma diferente de "já processado".
    """
    with get_session() as session:
        session.add(ContratacaoEnriquecida(**contratacao))
        try:
            session.commit()
            return "inserido"
        except IntegrityError:
            session.rollback()
            return "duplicata"
        except SQLAlchemyError as erro:
            logger.error(
                "Falha ao salvar contratação %s: %s",
                contratacao.get("numero_controle_pncp"),
                erro,
            )
            session.rollback()
            return "erro"


def atualizar_classificacao(numero_controle_pncp: str, categoria: str, resumo: str, risco: str) -> bool:
    """Atualiza só os campos de classificação de um registro já existente.

    Usado para reclassificar um item que tinha ficado com o fallback
    (`unclassified`/`UNKNOWN`) numa execução anterior. Retorna False se o
    registro não existir ou se a atualização falhar.
    """
    with get_session() as session:
        registro = session.scalar(
            select(ContratacaoEnriquecida).where(
                ContratacaoEnriquecida.numero_controle_pncp == numero_controle_pncp
            )
        )
        if registro is None:
            return False

        registro.categoria = categoria
        registro.resumo = resumo
        registro.risco = risco

        try:
            session.commit()
            return True
        except SQLAlchemyError as erro:
            logger.error("Falha ao atualizar classificação de %s: %s", numero_controle_pncp, erro)
            session.rollback()
            return False


def listar(limite: int = 50) -> list[dict]:
    """Retorna as contratações mais recentes, mais novas primeiro."""
    with get_session() as session:
        registros = session.scalars(
            select(ContratacaoEnriquecida)
            .order_by(ContratacaoEnriquecida.criado_em.desc())
            .limit(limite)
        )
        return [
            {
                "numero_controle_pncp": r.numero_controle_pncp,
                "orgao": r.orgao,
                "objeto_compra": r.objeto_compra,
                "valor_estimado": r.valor_estimado,
                "data_publicacao": r.data_publicacao,
                "categoria": r.categoria,
                "resumo": r.resumo,
                "risco": r.risco,
            }
            for r in registros
        ]


def contar() -> int:
    with get_session() as session:
        return session.query(ContratacaoEnriquecida).count()
