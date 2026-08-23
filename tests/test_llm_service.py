from app.ai.llm_service import _extrair_json, _validar_enriquecimento


def test_extrai_json_limpo():
    resultado = _extrair_json('{"category": "health", "summary": "resumo", "risk_level": "LOW"}')
    assert resultado == {"category": "health", "summary": "resumo", "risk_level": "LOW"}


def test_extrai_json_envolvido_em_markdown():
    # Comportamento comum de LLM: envolver a resposta em texto/bloco de código
    # mesmo quando instruído a responder só com JSON.
    bruto = 'Aqui está:\n```json\n{"category": "technology", "summary": "x", "risk_level": "MEDIUM"}\n```'
    resultado = _extrair_json(bruto)
    assert resultado == {"category": "technology", "summary": "x", "risk_level": "MEDIUM"}


def test_extrai_json_retorna_none_quando_nao_ha_json():
    assert _extrair_json("desculpe, não consigo classificar isso.") is None


def test_validar_enriquecimento_usa_dados_do_modelo():
    dados = {"category": "health", "summary": "resumo", "risk_level": "low"}
    resultado = _validar_enriquecimento(dados, "texto original")
    assert resultado == {"category": "health", "summary": "resumo", "risk_level": "LOW"}


def test_validar_enriquecimento_cai_em_fallback_seguro_sem_dados():
    resultado = _validar_enriquecimento(None, "texto original de fallback")
    assert resultado == {
        "category": "unclassified",
        "summary": "texto original de fallback",
        "risk_level": "UNKNOWN",
    }


def test_validar_enriquecimento_preenche_campos_ausentes():
    # Modelo devolveu JSON válido, mas incompleto.
    resultado = _validar_enriquecimento({"category": "services"}, "texto original")
    assert resultado["category"] == "services"
    assert resultado["summary"] == "texto original"
    assert resultado["risk_level"] == "UNKNOWN"
