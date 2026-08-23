import pytest
from sqlalchemy import create_engine

from app.database import connection, repository


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Banco SQLite isolado em disco temporário, um por teste."""
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", future=True)
    monkeypatch.setattr(connection, "engine", engine)
    connection.Base.metadata.create_all(engine)
    yield repository
    connection.Base.metadata.drop_all(engine)


def _contratacao(numero="123"):
    return {
        "numero_controle_pncp": numero,
        "orgao": "Prefeitura Teste",
        "objeto_compra": "Compra de teste",
        "valor_estimado": 100.0,
        "data_publicacao": "2026-01-01",
        "categoria": "services",
        "resumo": "resumo",
        "risco": "LOW",
    }


def test_salvar_novo_registro(db):
    assert db.salvar(_contratacao()) == "inserido"
    assert db.contar() == 1


def test_salvar_duplicata_nao_insere_duas_vezes(db):
    assert db.salvar(_contratacao("dup-1")) == "inserido"
    assert db.salvar(_contratacao("dup-1")) == "duplicata"
    assert db.contar() == 1




def test_existe_reflete_o_banco(db):
    assert db.existe("abc") is False
    db.salvar(_contratacao("abc"))
    assert db.existe("abc") is True


def test_listar_retorna_os_salvos(db):
    db.salvar(_contratacao("a"))
    db.salvar(_contratacao("b"))
    resultado = db.listar(limite=10)
    assert len(resultado) == 2
    assert {r["numero_controle_pncp"] for r in resultado} == {"a", "b"}


def test_status_ausente_quando_nao_existe(db):
    assert db.status("nao-existe") == "ausente"


def test_status_pendente_quando_ficou_com_fallback(db):
    pendente = _contratacao("pend-1")
    pendente["categoria"] = db.CLASSIFICACAO_PENDENTE
    pendente["risco"] = "UNKNOWN"
    db.salvar(pendente)

    assert db.status("pend-1") == "pendente"


def test_status_classificado_quando_tem_categoria_real(db):
    db.salvar(_contratacao("class-1"))
    assert db.status("class-1") == "classificado"


def test_atualizar_classificacao_muda_registro_existente(db):
    pendente = _contratacao("upd-1")
    pendente["categoria"] = db.CLASSIFICACAO_PENDENTE
    pendente["risco"] = "UNKNOWN"
    db.salvar(pendente)

    assert db.atualizar_classificacao("upd-1", categoria="health", resumo="novo resumo", risco="LOW") is True
    assert db.status("upd-1") == "classificado"

    registro = db.listar(limite=10)[0]
    assert registro["categoria"] == "health"
    assert registro["resumo"] == "novo resumo"
    assert registro["risco"] == "LOW"


def test_atualizar_classificacao_de_registro_inexistente_retorna_false(db):
    assert db.atualizar_classificacao("nao-existe", categoria="health", resumo="x", risco="LOW") is False
