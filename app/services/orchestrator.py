"""Orquestra o pipeline completo: coleta -> enriquecimento com IA -> persistência."""
from __future__ import annotations

from datetime import date, timedelta

from app.ai.llm_service import LLMService
from app.core.config import CODIGO_MODALIDADE_PADRAO
from app.core.logger import get_logger
from app.database import repository
from app.database.connection import init_db
from app.database.repository import (
    CATEGORIA_MAX_LEN,
    CLASSIFICACAO_PENDENTE,
    DATA_PUBLICACAO_MAX_LEN,
    NUMERO_CONTROLE_MAX_LEN,
    ORGAO_MAX_LEN,
    RISCO_MAX_LEN,
)
from app.rpa.scraper import ErroColetaPNCP, buscar_contratacoes

logger = get_logger(__name__)

_llm_service = LLMService()


_CHAVES_ENRIQUECIMENTO = {"category", "summary", "risk_level"}


def _campos_classificacao(enriquecimento: dict) -> dict:
    """Mapeia a saída do LLM para os campos do banco, truncando para caber
    nas colunas (ver `repository.CATEGORIA_MAX_LEN` / `RISCO_MAX_LEN`)."""
    return {
        "categoria": str(enriquecimento["category"])[:CATEGORIA_MAX_LEN],
        "resumo": enriquecimento["summary"],
        "risco": str(enriquecimento["risk_level"])[:RISCO_MAX_LEN],
    }


def _enriquecimento_valido(valor: object) -> bool:
    """Confere se a saída do LLM tem o formato esperado antes de usar.

    `LLMService.enrich()` sempre passa pela validação de
    `_validar_enriquecimento()` internamente, então isso não deveria
    disparar hoje - mas é a fronteira onde o orquestrador consome esse
    resultado, e não custa não confiar cegamente no contrato de um módulo
    externo (um novo provedor de LLM que não passe por lá, por exemplo).
    """
    return isinstance(valor, dict) and _CHAVES_ENRIQUECIMENTO.issubset(valor.keys())


def executar_pipeline(
    dias: int = 1,
    codigo_modalidade: int = CODIGO_MODALIDADE_PADRAO,
    max_paginas: int | None = None,
) -> dict:
    """Busca contratações publicadas nos últimos `dias` dias, classifica cada
    uma com o LLM configurado e salva o resultado no banco.

    `max_paginas=None` (padrão) coleta todo o período, sem limite artificial.

    Resiliência:
    - Falha ao consultar o PNCP não derruba o processo com uma exceção não
      tratada: é registrada e devolvida no resultado como `erro`.
    - Falha ao chamar o LLM não interrompe o pipeline: o item é salvo com uma
      classificação padrão (`unclassified` / `UNKNOWN`) - e fica marcado como
      pendente, para que uma execução futura tente classificá-lo de novo em
      vez de ficar preso nesse estado para sempre.
    - Um item que não vem como um objeto válido, ou sem `numeroControlePNCP`
      (não dá para deduplicar com segurança sem essa chave), é contado em
      `itens_invalidos` e pulado, em vez de derrubar o processamento dos
      itens seguintes.
    - Uma falha ao salvar no banco (`falhas_ao_salvar`) é contada separada de
      uma duplicata genuína (`duplicadas`) - são situações diferentes: uma é
      "já processado com sucesso antes", a outra é "não conseguimos persistir
      esse item agora".
    - Itens já classificados com sucesso são pulados **antes** de chamar o
      LLM, para não gastar tempo/cota reclassificando o que execuções
      anteriores já processaram.
    """
    init_db()

    data_final = date.today()
    data_inicial = data_final - timedelta(days=dias)

    logger.info("Iniciando pipeline: %s a %s", data_inicial, data_final)

    try:
        coleta = buscar_contratacoes(data_inicial, data_final, codigo_modalidade, max_paginas)
    except ErroColetaPNCP as erro:
        logger.error("Coleta abortada: %s", erro)
        return {
            "coletadas": 0,
            "novas": 0,
            "reclassificadas": 0,
            "duplicadas": 0,
            "falhas_llm": 0,
            "falhas_ao_salvar": 0,
            "itens_invalidos": 0,
            "erro": str(erro),
        }

    contratacoes = coleta["contratacoes"]

    novas = 0
    reclassificadas = 0
    duplicadas = 0
    falhas_llm = 0
    falhas_ao_salvar = 0
    itens_invalidos = 0

    for item in contratacoes:
        try:
            numero_controle = (item.get("numeroControlePNCP") or "").strip()
        except AttributeError:
            logger.warning("Item em formato inesperado (não é um objeto), ignorado: %r", item)
            itens_invalidos += 1
            continue

        if not numero_controle:
            logger.warning("Item sem numeroControlePNCP válido, ignorado (não dá para deduplicar com segurança)")
            itens_invalidos += 1
            continue

        # Trunca aqui para bater exatamente com o que vai ser salvo/consultado
        # no banco (colunas de tamanho fixo) - ver `repository.py` para o porquê.
        numero_controle = numero_controle[:NUMERO_CONTROLE_MAX_LEN]

        try:
            objeto = item.get("objetoCompra") or ""
            # A API pode devolver "orgaoEntidade": null (não só a chave ausente)
            # em registros incompletos - por isso o `or {}`, não só `.get(..., {})`.
            orgao = (item.get("orgaoEntidade") or {}).get("razaoSocial") or "Órgão não informado"
        except AttributeError as erro:
            logger.warning("Item malformado ignorado (%s): %s", numero_controle, erro)
            itens_invalidos += 1
            continue

        orgao = str(orgao)[:ORGAO_MAX_LEN]
        data_publicacao = item.get("dataPublicacaoPncp")
        if data_publicacao is not None:
            data_publicacao = str(data_publicacao)[:DATA_PUBLICACAO_MAX_LEN]

        estado = repository.status(numero_controle)

        if estado == "classificado":
            duplicadas += 1
            continue

        try:
            enriquecimento = _llm_service.enrich(f"{orgao}: {objeto}")
            if not _enriquecimento_valido(enriquecimento):
                raise ValueError(f"formato de enriquecimento inesperado: {enriquecimento!r}")
        except Exception as erro:
            logger.warning("Falha ao enriquecer com LLM (%s): %s", numero_controle, erro)
            enriquecimento = {
                "category": CLASSIFICACAO_PENDENTE,
                "summary": objeto[:300],
                "risk_level": "UNKNOWN",
            }
            falhas_llm += 1

        if estado == "pendente":
            # Já existe no banco de uma execução anterior que não conseguiu
            # classificar - só atualiza se dessa vez conseguiu de verdade.
            if enriquecimento["category"] != CLASSIFICACAO_PENDENTE:
                if repository.atualizar_classificacao(numero_controle, **_campos_classificacao(enriquecimento)):
                    reclassificadas += 1
                else:
                    falhas_ao_salvar += 1
            else:
                duplicadas += 1
            continue

        registro = {
            "numero_controle_pncp": numero_controle,
            "orgao": orgao,
            "objeto_compra": objeto,
            "valor_estimado": item.get("valorTotalEstimado"),
            "data_publicacao": data_publicacao,
            **_campos_classificacao(enriquecimento),
        }

        resultado_salvar = repository.salvar(registro)
        if resultado_salvar == "inserido":
            novas += 1
        elif resultado_salvar == "duplicata":
            duplicadas += 1
        else:
            falhas_ao_salvar += 1

    resultado = {
        "coletadas": len(contratacoes),
        "total_disponivel_no_periodo": coleta["total_disponivel"],
        "coleta_truncada": coleta["truncado"],
        "novas": novas,
        "reclassificadas": reclassificadas,
        "duplicadas": duplicadas,
        "falhas_llm": falhas_llm,
        "falhas_ao_salvar": falhas_ao_salvar,
        "itens_invalidos": itens_invalidos,
    }
    if coleta.get("erro_parcial"):
        resultado["erro_parcial_na_coleta"] = coleta["erro_parcial"]

    logger.info("Pipeline concluído: %s", resultado)
    return resultado
