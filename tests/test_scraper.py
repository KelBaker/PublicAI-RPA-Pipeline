from datetime import date
from unittest.mock import Mock, patch

import pytest
import requests

from app.rpa.scraper import ErroColetaPNCP, buscar_contratacoes


def _resposta(data: list[dict], total_registros: int, total_paginas: int) -> Mock:
    mock = Mock()
    mock.json.return_value = {
        "data": data,
        "totalRegistros": total_registros,
        "totalPaginas": total_paginas,
        "numeroPagina": 1,
    }
    mock.raise_for_status = Mock()
    return mock


@patch("app.rpa.scraper.time.sleep", return_value=None)
@patch("app.rpa.scraper.requests.get")
def test_coleta_todas_as_paginas_sem_limite(mock_get, _mock_sleep):
    mock_get.side_effect = [
        _resposta([{"numeroControlePNCP": "1"}], total_registros=2, total_paginas=2),
        _resposta([{"numeroControlePNCP": "2"}], total_registros=2, total_paginas=2),
    ]

    resultado = buscar_contratacoes(date(2026, 1, 1), date(2026, 1, 2), codigo_modalidade=8)

    assert len(resultado["contratacoes"]) == 2
    assert resultado["total_disponivel"] == 2
    assert resultado["truncado"] is False
    assert resultado["erro_parcial"] is None


@patch("app.rpa.scraper.time.sleep", return_value=None)
@patch("app.rpa.scraper.requests.get")
def test_max_paginas_trunca_e_sinaliza(mock_get, _mock_sleep):
    # A API reporta 5 páginas disponíveis, mas limitamos a coleta a 1.
    mock_get.side_effect = [
        _resposta([{"numeroControlePNCP": "1"}], total_registros=5, total_paginas=5),
    ]

    resultado = buscar_contratacoes(
        date(2026, 1, 1), date(2026, 1, 2), codigo_modalidade=8, max_paginas=1
    )

    assert len(resultado["contratacoes"]) == 1
    assert resultado["total_disponivel"] == 5
    assert resultado["truncado"] is True
    assert resultado["erro_parcial"] is None


@patch("app.rpa.scraper.time.sleep", return_value=None)
@patch("app.rpa.scraper.requests.get")
def test_falha_na_primeira_pagina_levanta_erro_sem_nada_coletado(mock_get, _mock_sleep):
    mock_get.side_effect = requests.exceptions.ConnectionError("recusado")

    with pytest.raises(ErroColetaPNCP):
        buscar_contratacoes(date(2026, 1, 1), date(2026, 1, 2), codigo_modalidade=8)


@patch("app.rpa.scraper.time.sleep", return_value=None)
@patch("app.rpa.scraper.requests.get")
def test_falha_apos_paginas_coletadas_preserva_progresso(mock_get, _mock_sleep):
    # Página 1 funciona; página 2 falha em todas as tentativas de retry.
    mock_get.side_effect = [
        _resposta([{"numeroControlePNCP": "1"}], total_registros=3, total_paginas=3),
        requests.exceptions.ConnectionError("caiu"),
        requests.exceptions.ConnectionError("caiu de novo"),
    ]

    resultado = buscar_contratacoes(date(2026, 1, 1), date(2026, 1, 2), codigo_modalidade=8)

    # Não perde o que já tinha coletado com sucesso, não levanta exceção.
    assert len(resultado["contratacoes"]) == 1
    assert resultado["contratacoes"][0]["numeroControlePNCP"] == "1"
    assert resultado["truncado"] is True
    assert resultado["erro_parcial"] is not None


@patch("app.rpa.scraper.time.sleep", return_value=None)
@patch("app.rpa.scraper.requests.get")
def test_pagina_vazia_antes_do_esperado_sinaliza_paginacao_inconsistente(mock_get, _mock_sleep):
    # A API diz que há 3 páginas, mas a página 2 volta sem nenhum item -
    # paginação inconsistente, não o fim normal dos resultados.
    mock_get.side_effect = [
        _resposta([{"numeroControlePNCP": "1"}], total_registros=25, total_paginas=3),
        _resposta([], total_registros=25, total_paginas=3),
    ]

    resultado = buscar_contratacoes(date(2026, 1, 1), date(2026, 1, 2), codigo_modalidade=8)

    assert len(resultado["contratacoes"]) == 1
    assert resultado["truncado"] is True
    assert resultado["erro_parcial"] is not None
