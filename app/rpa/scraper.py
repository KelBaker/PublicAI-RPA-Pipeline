"""Cliente da API pública de Contratações do PNCP.

O PNCP (Portal Nacional de Contratações Públicas) expõe uma API REST oficial
do governo federal, sem necessidade de autenticação, com os dados de
licitações e contratações publicadas por órgãos públicos brasileiros.
Documentação: https://www.gov.br/pncp/pt-br/pncp/manuais
"""
from __future__ import annotations

import time
from datetime import date

import requests

from app.core.config import PNCP_BASE_URL
from app.core.logger import get_logger

logger = get_logger(__name__)

REQUEST_TIMEOUT = 30
PAUSA_ENTRE_PAGINAS = 1.0  # segundos - recomendado pela documentação do PNCP
TENTATIVAS_POR_PAGINA = 2  # 1 tentativa original + 1 retry em falha transitória
PAUSA_ENTRE_TENTATIVAS = 2.0  # segundos

# None = sem limite, coleta todas as páginas disponíveis no período.
# Um número baixo aqui corta a coleta silenciosamente se não for sinalizado -
# por isso `buscar_contratacoes` sempre avisa quando o corte acontece.
SEM_LIMITE_DE_PAGINAS = None


class ErroColetaPNCP(Exception):
    """Erro de rede/HTTP ao consultar a API do PNCP, sem nenhum dado recuperado."""


def _buscar_pagina(params: dict) -> dict:
    """Busca uma página, com um retry simples em caso de falha transitória de rede."""
    ultimo_erro: Exception | None = None

    for tentativa in range(1, TENTATIVAS_POR_PAGINA + 1):
        try:
            response = requests.get(
                f"{PNCP_BASE_URL}/contratacoes/publicacao",
                params=params,
                timeout=REQUEST_TIMEOUT,
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as erro:
            ultimo_erro = erro
            if tentativa < TENTATIVAS_POR_PAGINA:
                logger.warning(
                    "Falha na página %s (tentativa %d/%d): %s - tentando de novo em %.0fs",
                    params.get("pagina"),
                    tentativa,
                    TENTATIVAS_POR_PAGINA,
                    erro,
                    PAUSA_ENTRE_TENTATIVAS,
                )
                time.sleep(PAUSA_ENTRE_TENTATIVAS)

    raise ErroColetaPNCP(
        f"Falha ao consultar o PNCP (página {params.get('pagina')}): {ultimo_erro}"
    ) from ultimo_erro


def buscar_contratacoes(
    data_inicial: date,
    data_final: date,
    codigo_modalidade: int,
    max_paginas: int | None = SEM_LIMITE_DE_PAGINAS,
) -> dict:
    """Busca contratações publicadas no PNCP dentro do período informado.

    Percorre a paginação da API até esgotar os resultados ou atingir
    `max_paginas` (se informado). Retorna um dicionário com:
    - `contratacoes`: lista de contratações no formato original da API
    - `total_disponivel`: quantas contratações a API reporta ter no período
    - `truncado`: True se a coleta parou antes do total disponível
      (por `max_paginas` ou por falha de rede numa página)
    - `erro_parcial`: mensagem do erro que interrompeu a coleta, se houver
      (None quando a coleta terminou normalmente)

    Se a primeira página falhar (nenhum dado coletado ainda), levanta
    `ErroColetaPNCP` - não há nada de útil para devolver. Se a falha
    acontecer depois de páginas já coletadas com sucesso, a coleta é
    interrompida e o que já foi buscado é devolvido em vez de descartado.
    """
    contratacoes: list[dict] = []
    pagina = 1
    total_registros = 0
    total_paginas = 0
    erro_parcial: str | None = None

    while max_paginas is None or pagina <= max_paginas:
        params = {
            "dataInicial": data_inicial.strftime("%Y%m%d"),
            "dataFinal": data_final.strftime("%Y%m%d"),
            "codigoModalidadeContratacao": codigo_modalidade,
            "pagina": pagina,
        }

        try:
            corpo = _buscar_pagina(params)
        except ErroColetaPNCP as erro:
            if not contratacoes:
                raise
            logger.warning("Coleta interrompida na página %d, mantendo o já coletado: %s", pagina, erro)
            erro_parcial = str(erro)
            break

        resultados_pagina = corpo.get("data", [])
        total_registros = corpo.get("totalRegistros", total_registros)
        total_paginas = corpo.get("totalPaginas", pagina)

        if not resultados_pagina:
            if pagina < total_paginas:
                # A API disse que haveria mais páginas, mas essa veio vazia -
                # paginação inconsistente, não o fim normal dos resultados.
                # Não é o mesmo tipo de falha de `_buscar_pagina` (a chamada
                # funcionou, o conteúdo que não bateu), mas o efeito para quem
                # consome o resultado é o mesmo: coleta incompleta, tem que avisar.
                erro_parcial = (
                    f"Página {pagina} veio vazia antes do esperado "
                    f"(API reportou {total_paginas} páginas no total) - "
                    "paginação da API pode estar inconsistente."
                )
                logger.warning(erro_parcial)
            break

        contratacoes.extend(resultados_pagina)
        logger.info(
            "Página %d/%d: %d contratações coletadas",
            pagina,
            total_paginas,
            len(resultados_pagina),
        )

        if pagina >= total_paginas:
            break

        pagina += 1
        time.sleep(PAUSA_ENTRE_PAGINAS)

    cortou_por_limite = max_paginas is not None and pagina >= max_paginas and len(contratacoes) < total_registros
    truncado = cortou_por_limite or erro_parcial is not None

    if erro_parcial:
        pass  # já logado como warning acima, com o motivo específico
    elif cortou_por_limite:
        logger.warning(
            "Coleta truncada em %d páginas: %d de %d contratações disponíveis no período (%.0f%%). "
            "Aumente ou remova max_paginas para coletar tudo.",
            max_paginas,
            len(contratacoes),
            total_registros,
            (len(contratacoes) / total_registros * 100) if total_registros else 0,
        )
    else:
        logger.info("Coleta finalizada: %d contratações no total", len(contratacoes))

    return {
        "contratacoes": contratacoes,
        "total_disponivel": total_registros,
        "truncado": truncado,
        "erro_parcial": erro_parcial,
    }
