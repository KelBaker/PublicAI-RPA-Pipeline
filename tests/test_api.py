from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.main import app


def _client() -> TestClient:
    return TestClient(app)


@patch("app.api.main.init_db", return_value=None)
def test_health_check(_mock_init_db):
    with _client() as client:
        response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "servico": "Classificador de Licitações Públicas"}


@patch("app.api.main.init_db", return_value=None)
@patch("app.api.main.repository")
def test_listar_contratacoes(mock_repo, _mock_init_db):
    mock_repo.listar.return_value = [{"numero_controle_pncp": "1"}]

    with _client() as client:
        response = client.get("/contratacoes?limite=10")

    assert response.status_code == 200
    assert response.json() == [{"numero_controle_pncp": "1"}]
    mock_repo.listar.assert_called_once_with(10)


@patch("app.api.main.init_db", return_value=None)
def test_listar_contratacoes_limite_invalido_retorna_422(_mock_init_db):
    with _client() as client:
        assert client.get("/contratacoes?limite=0").status_code == 422
        assert client.get("/contratacoes?limite=abc").status_code == 422
        assert client.get("/contratacoes?limite=999999").status_code == 422


@patch("app.api.main.init_db", return_value=None)
@patch("app.api.main.executar_pipeline")
def test_executar_pipeline_sucesso(mock_executar, _mock_init_db):
    mock_executar.return_value = {"coletadas": 5, "novas": 5}

    with _client() as client:
        response = client.post("/pipeline/executar?dias=1&max_paginas=3")

    assert response.status_code == 200
    assert response.json() == {"coletadas": 5, "novas": 5}
    mock_executar.assert_called_once_with(dias=1, codigo_modalidade=8, max_paginas=3)


@patch("app.api.main.init_db", return_value=None)
@patch("app.api.main.executar_pipeline")
def test_executar_pipeline_falha_vira_502_sem_vazar_detalhe_interno(mock_executar, _mock_init_db):
    # O detalhe técnico completo (hostname, stack de conexão) não pode
    # aparecer na resposta HTTP - só no log do servidor.
    mock_executar.return_value = {
        "erro": "ConnectionError: host=127.0.0.1 port=1 detalhe-tecnico-interno"
    }

    with _client() as client:
        response = client.post("/pipeline/executar?dias=1")

    assert response.status_code == 502
    corpo = response.json()
    assert "127.0.0.1" not in corpo["detail"]
    assert "detalhe-tecnico-interno" not in corpo["detail"]


@patch("app.api.main.init_db", return_value=None)
def test_executar_pipeline_parametros_invalidos_retornam_422(_mock_init_db):
    with _client() as client:
        assert client.post("/pipeline/executar?dias=0").status_code == 422
        assert client.post("/pipeline/executar?dias=100").status_code == 422
        assert client.post("/pipeline/executar?max_paginas=0").status_code == 422
        assert client.post("/pipeline/executar?dias=abc").status_code == 422
