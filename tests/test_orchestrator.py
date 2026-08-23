from unittest.mock import patch

from app.rpa.scraper import ErroColetaPNCP
from app.services import orchestrator

_SEM_ORGAO_PADRAO = object()


def _item(numero="1", objeto="Compra de teste", orgao_entidade=_SEM_ORGAO_PADRAO):
    if orgao_entidade is _SEM_ORGAO_PADRAO:
        orgao_entidade = {"razaoSocial": "Prefeitura X"}
    return {
        "numeroControlePNCP": numero,
        "objetoCompra": objeto,
        "orgaoEntidade": orgao_entidade,
        "valorTotalEstimado": 100.0,
        "dataPublicacaoPncp": "2026-01-01",
    }


def _coleta(itens, truncado=False, erro_parcial=None):
    return {
        "contratacoes": itens,
        "total_disponivel": len(itens),
        "truncado": truncado,
        "erro_parcial": erro_parcial,
    }


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.repository")
@patch("app.services.orchestrator.buscar_contratacoes")
def test_item_ja_classificado_nao_chama_llm(mock_buscar, mock_repo, _mock_init_db):
    mock_buscar.return_value = _coleta([_item("dup")])
    mock_repo.status.return_value = "classificado"

    with patch.object(orchestrator._llm_service, "enrich") as mock_enrich:
        resultado = orchestrator.executar_pipeline(dias=1)

    mock_enrich.assert_not_called()
    mock_repo.salvar.assert_not_called()
    assert resultado["duplicadas"] == 1
    assert resultado["novas"] == 0


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.repository")
@patch("app.services.orchestrator.buscar_contratacoes")
def test_item_novo_chama_llm_e_salva(mock_buscar, mock_repo, _mock_init_db):
    mock_buscar.return_value = _coleta([_item("novo")])
    mock_repo.status.return_value = "ausente"
    mock_repo.salvar.return_value = "inserido"

    enriquecimento = {"category": "health", "summary": "resumo", "risk_level": "LOW"}
    with patch.object(orchestrator._llm_service, "enrich", return_value=enriquecimento) as mock_enrich:
        resultado = orchestrator.executar_pipeline(dias=1)

    mock_enrich.assert_called_once()
    assert resultado["novas"] == 1
    assert resultado["falhas_llm"] == 0

    registro_salvo = mock_repo.salvar.call_args[0][0]
    assert registro_salvo["categoria"] == "health"
    assert registro_salvo["numero_controle_pncp"] == "novo"


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.repository")
@patch("app.services.orchestrator.buscar_contratacoes")
def test_falha_do_llm_usa_fallback_e_continua(mock_buscar, mock_repo, _mock_init_db):
    mock_buscar.return_value = _coleta([_item("falha-llm")])
    mock_repo.status.return_value = "ausente"
    mock_repo.salvar.return_value = "inserido"

    with patch.object(orchestrator._llm_service, "enrich", side_effect=RuntimeError("indisponível")):
        resultado = orchestrator.executar_pipeline(dias=1)

    assert resultado["falhas_llm"] == 1
    assert resultado["novas"] == 1

    registro_salvo = mock_repo.salvar.call_args[0][0]
    assert registro_salvo["categoria"] == "unclassified"
    assert registro_salvo["risco"] == "UNKNOWN"


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.repository")
@patch("app.services.orchestrator.buscar_contratacoes")
def test_item_com_orgao_entidade_nulo_usa_valor_padrao_e_continua(mock_buscar, mock_repo, _mock_init_db):
    # "orgaoEntidade" presente na resposta da API mas com valor null - o item
    # continua sendo processado normalmente, só com um nome de órgão padrão.
    mock_buscar.return_value = _coleta([_item("com-orgao-nulo", orgao_entidade=None)])
    mock_repo.status.return_value = "ausente"
    mock_repo.salvar.return_value = "inserido"

    enriquecimento = {"category": "services", "summary": "resumo", "risk_level": "LOW"}
    with patch.object(orchestrator._llm_service, "enrich", return_value=enriquecimento) as mock_enrich:
        resultado = orchestrator.executar_pipeline(dias=1)

    mock_enrich.assert_called_once_with("Órgão não informado: Compra de teste")
    assert resultado["itens_invalidos"] == 0
    assert resultado["novas"] == 1

    registro_salvo = mock_repo.salvar.call_args[0][0]
    assert registro_salvo["orgao"] == "Órgão não informado"


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.repository")
@patch("app.services.orchestrator.buscar_contratacoes")
def test_item_com_orgao_entidade_em_formato_inesperado_e_pulado(mock_buscar, mock_repo, _mock_init_db):
    # "orgaoEntidade" com um tipo que não tem .get() (ex.: string em vez de dict).
    mock_buscar.return_value = _coleta([_item("formato-invalido", orgao_entidade="nao e um dict")])
    mock_repo.status.return_value = "ausente"

    with patch.object(orchestrator._llm_service, "enrich") as mock_enrich:
        resultado = orchestrator.executar_pipeline(dias=1)

    mock_enrich.assert_not_called()
    mock_repo.salvar.assert_not_called()
    assert resultado["itens_invalidos"] == 1
    assert resultado["novas"] == 0


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.repository")
@patch("app.services.orchestrator.buscar_contratacoes")
def test_item_que_nao_e_um_objeto_e_pulado_sem_derrubar_os_seguintes(mock_buscar, mock_repo, _mock_init_db):
    # Um item no meio da lista vem como string em vez de dict (formato
    # totalmente inesperado) - não pode derrubar o processamento do item
    # válido que vem depois dele na mesma lista.
    mock_buscar.return_value = _coleta(
        [_item("valido-1"), "isso-nao-e-um-dict", _item("valido-2")]
    )
    mock_repo.status.return_value = "ausente"
    mock_repo.salvar.return_value = "inserido"

    enriquecimento = {"category": "services", "summary": "resumo", "risk_level": "LOW"}
    with patch.object(orchestrator._llm_service, "enrich", return_value=enriquecimento):
        resultado = orchestrator.executar_pipeline(dias=1)

    assert resultado["itens_invalidos"] == 1
    assert resultado["novas"] == 2
    numeros_salvos = {c.args[0]["numero_controle_pncp"] for c in mock_repo.salvar.call_args_list}
    assert numeros_salvos == {"valido-1", "valido-2"}


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.repository")
@patch("app.services.orchestrator.buscar_contratacoes")
def test_itens_sem_numero_controle_nao_sao_tratados_como_duplicata_um_do_outro(mock_buscar, mock_repo, _mock_init_db):
    # Dois itens DIFERENTES sem numeroControlePNCP válido - sem essa chave não
    # dá para deduplicar com segurança; o segundo não pode ser silenciosamente
    # contado como "duplicata" do primeiro só porque ambos têm chave vazia.
    mock_buscar.return_value = _coleta(
        [_item(numero="", objeto="Compra A"), _item(numero="", objeto="Compra B")]
    )
    mock_repo.status.return_value = "ausente"

    with patch.object(orchestrator._llm_service, "enrich") as mock_enrich:
        resultado = orchestrator.executar_pipeline(dias=1)

    mock_enrich.assert_not_called()
    mock_repo.salvar.assert_not_called()
    assert resultado["itens_invalidos"] == 2
    assert resultado["duplicadas"] == 0
    assert resultado["novas"] == 0


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.repository")
@patch("app.services.orchestrator.buscar_contratacoes")
def test_item_pendente_e_reclassificado_com_sucesso(mock_buscar, mock_repo, _mock_init_db):
    # Item já existe no banco, mas ficou "unclassified" de uma execução
    # anterior (o LLM tinha falhado). Dessa vez o LLM funciona - deve
    # atualizar a classificação existente, não inserir de novo.
    mock_buscar.return_value = _coleta([_item("pendente-1")])
    mock_repo.status.return_value = "pendente"
    mock_repo.atualizar_classificacao.return_value = True

    enriquecimento = {"category": "health", "summary": "resumo bom", "risk_level": "LOW"}
    with patch.object(orchestrator._llm_service, "enrich", return_value=enriquecimento):
        resultado = orchestrator.executar_pipeline(dias=1)

    mock_repo.atualizar_classificacao.assert_called_once_with(
        "pendente-1", categoria="health", resumo="resumo bom", risco="LOW"
    )
    mock_repo.salvar.assert_not_called()
    assert resultado["reclassificadas"] == 1
    assert resultado["novas"] == 0
    assert resultado["duplicadas"] == 0


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.repository")
@patch("app.services.orchestrator.buscar_contratacoes")
def test_item_pendente_continua_pendente_se_llm_falhar_de_novo(mock_buscar, mock_repo, _mock_init_db):
    mock_buscar.return_value = _coleta([_item("pendente-2")])
    mock_repo.status.return_value = "pendente"

    with patch.object(orchestrator._llm_service, "enrich", side_effect=RuntimeError("indisponível")):
        resultado = orchestrator.executar_pipeline(dias=1)

    mock_repo.atualizar_classificacao.assert_not_called()
    mock_repo.salvar.assert_not_called()
    assert resultado["reclassificadas"] == 0
    assert resultado["duplicadas"] == 1
    assert resultado["falhas_llm"] == 1


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.buscar_contratacoes")
def test_falha_de_coleta_nao_derruba_pipeline(mock_buscar, _mock_init_db):
    mock_buscar.side_effect = ErroColetaPNCP("PNCP fora do ar")

    resultado = orchestrator.executar_pipeline(dias=1)

    assert resultado["coletadas"] == 0
    assert "erro" in resultado


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.repository")
@patch("app.services.orchestrator.buscar_contratacoes")
def test_campos_de_texto_sao_truncados_antes_de_salvar(mock_buscar, mock_repo, _mock_init_db):
    # SQLite (usado em dev/testes) não aplica limite de VARCHAR, mas Postgres
    # (produção) rejeitaria com erro - o truncamento tem que acontecer aqui,
    # antes do repositório, para não depender do banco pegar isso.
    item_com_campos_longos = _item(
        numero="N" * 200,
        orgao_entidade={"razaoSocial": "O" * 500},
    )
    item_com_campos_longos["dataPublicacaoPncp"] = "D" * 100

    mock_buscar.return_value = _coleta([item_com_campos_longos])
    mock_repo.status.return_value = "ausente"
    mock_repo.salvar.return_value = "inserido"

    enriquecimento = {"category": "C" * 200, "summary": "resumo", "risk_level": "R" * 200}
    with patch.object(orchestrator._llm_service, "enrich", return_value=enriquecimento):
        orchestrator.executar_pipeline(dias=1)

    registro = mock_repo.salvar.call_args[0][0]
    assert len(registro["numero_controle_pncp"]) == 64
    assert len(registro["orgao"]) == 255
    assert len(registro["data_publicacao"]) == 32
    assert len(registro["categoria"]) == 64
    assert len(registro["risco"]) == 16


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.repository")
@patch("app.services.orchestrator.buscar_contratacoes")
def test_falha_ao_salvar_e_contada_separado_de_duplicata(mock_buscar, mock_repo, _mock_init_db):
    mock_buscar.return_value = _coleta([_item("erro-salvar")])
    mock_repo.status.return_value = "ausente"
    mock_repo.salvar.return_value = "erro"

    enriquecimento = {"category": "services", "summary": "resumo", "risk_level": "LOW"}
    with patch.object(orchestrator._llm_service, "enrich", return_value=enriquecimento):
        resultado = orchestrator.executar_pipeline(dias=1)

    assert resultado["falhas_ao_salvar"] == 1
    assert resultado["duplicadas"] == 0
    assert resultado["novas"] == 0


@patch("app.services.orchestrator.init_db", return_value=None)
@patch("app.services.orchestrator.repository")
@patch("app.services.orchestrator.buscar_contratacoes")
def test_enriquecimento_em_formato_inesperado_cai_no_fallback(mock_buscar, mock_repo, _mock_init_db):
    # Mesmo sem o LLM lançar exceção, um retorno fora do formato esperado
    # (ex.: um provedor novo que não passe pela validação interna) não pode
    # derrubar o pipeline nem ser usado como está.
    mock_buscar.return_value = _coleta([_item("formato-llm-invalido")])
    mock_repo.status.return_value = "ausente"
    mock_repo.salvar.return_value = "inserido"

    with patch.object(orchestrator._llm_service, "enrich", return_value="isso-nao-e-um-dict"):
        resultado = orchestrator.executar_pipeline(dias=1)

    assert resultado["falhas_llm"] == 1
    assert resultado["novas"] == 1

    registro_salvo = mock_repo.salvar.call_args[0][0]
    assert registro_salvo["categoria"] == "unclassified"
    assert registro_salvo["risco"] == "UNKNOWN"
