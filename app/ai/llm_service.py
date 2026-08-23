"""Enriquecimento de texto via LLM, com suporte a múltiplos provedores.

- ollama: modelo local, gratuito, o dado nunca sai da máquina (padrão).
- groq: API cloud gratuita e rápida (ex.: openai/gpt-oss-120b), sem instalação local.
- openai: fallback pago, opcional.

Todos os provedores recebem a mesma instrução: classificar o texto e
devolver um JSON com `category`, `summary` e `risk_level`. A resposta é
sempre validada antes de ser usada - se o modelo devolver algo fora do
formato esperado, o enriquecimento cai num valor padrão seguro em vez de
quebrar o pipeline.
"""
from __future__ import annotations

import json
import re
import time
from typing import Optional

import requests

from app.core.config import (
    GROQ_API_KEY,
    GROQ_MODEL,
    LLM_API_KEY,
    LLM_PROVIDER,
    OLLAMA_MODEL,
    OLLAMA_URL,
    OPENAI_MODEL,
)
from app.core.logger import get_logger

logger = get_logger(__name__)

_REQUEST_TIMEOUT = (5, 60)  # (conectar, ler resposta)

_PROMPT_TEMPLATE = """Classifique o objeto de contratação pública abaixo.

Critério para risk_level (baseado só no texto, sem acesso a outros dados):
- HIGH: objeto descrito de forma vaga/genérica para um valor alto, ou linguagem que sugere direcionamento a um fornecedor específico.
- MEDIUM: objeto claro, mas com algum termo incomum, valor destoante do usual para o tipo de compra, ou detalhe que mereça checagem manual.
- LOW: objeto comum, descrição específica e compatível com o tipo de compra (a maioria dos casos).

Isso é um indicador para triagem inicial, não uma auditoria - na dúvida, prefira MEDIUM a HIGH.

Responda APENAS com um JSON válido, sem nenhum texto antes ou depois, no formato:
{{"category": "<uma categoria em ingles, ex: health, education, infrastructure, technology, services, other>", "summary": "<resumo em ate 2 frases, em portugues>", "risk_level": "<LOW, MEDIUM ou HIGH>"}}

TEXTO:
{text}
"""


def _extrair_json(texto_bruto: str) -> Optional[dict]:
    """Extrai o primeiro objeto JSON válido de uma resposta de LLM.

    Modelos às vezes envolvem o JSON em texto ou blocos de código markdown,
    mesmo quando instruídos a responder apenas com JSON.
    """
    match = re.search(r"\{.*\}", texto_bruto, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def _validar_enriquecimento(dados: Optional[dict], texto_original: str) -> dict:
    """Garante os 3 campos esperados no resultado, com fallback seguro
    quando o modelo não devolveu um JSON no formato pedido."""
    if not dados:
        return {
            "category": "unclassified",
            "summary": texto_original[:300],
            "risk_level": "UNKNOWN",
        }

    return {
        "category": str(dados.get("category", "unclassified")),
        "summary": str(dados.get("summary", texto_original[:300])),
        "risk_level": str(dados.get("risk_level", "UNKNOWN")).upper(),
    }


class LLMService:
    def enrich(self, text: str) -> dict:
        if LLM_PROVIDER == "groq":
            return self._groq_enrich(text)
        if LLM_PROVIDER == "openai":
            return self._openai_enrich(text)
        return self._ollama_enrich(text)

    def _ollama_enrich(self, text: str) -> dict:
        payload = {
            "model": OLLAMA_MODEL,
            "prompt": _PROMPT_TEMPLATE.format(text=text),
            "format": "json",
            "stream": False,
        }
        response = requests.post(
            f"{OLLAMA_URL}/api/generate",
            json=payload,
            timeout=_REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        saida_bruta = response.json()["response"]
        return _validar_enriquecimento(_extrair_json(saida_bruta), text)

    def _groq_enrich(self, text: str) -> dict:
        headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
        payload = {
            "model": GROQ_MODEL,
            "messages": [{"role": "user", "content": _PROMPT_TEMPLATE.format(text=text)}],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
            # Modelos de raciocínio (ex.: gpt-oss) gastam bem mais tokens
            # "pensando" antes de responder quando isso não é limitado - o
            # plano gratuito do Groq tem um teto de tokens/minuto baixo o
            # bastante pra isso importar num lote de várias classificações
            # seguidas. "low" é suficiente pra uma classificação simples.
            "reasoning_effort": "low",
        }

        for tentativa in (1, 2):
            response = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers=headers,
                json=payload,
                timeout=_REQUEST_TIMEOUT,
            )
            if response.status_code == 429 and tentativa == 1:
                pausa = float(response.headers.get("retry-after", 2))
                logger.warning("Rate limit do Groq atingido, aguardando %.1fs antes de tentar de novo", pausa)
                time.sleep(pausa)
                continue
            response.raise_for_status()
            saida_bruta = response.json()["choices"][0]["message"]["content"]
            return _validar_enriquecimento(_extrair_json(saida_bruta), text)

    def _openai_enrich(self, text: str) -> dict:
        headers = {"Authorization": f"Bearer {LLM_API_KEY}"}
        payload = {
            "model": OPENAI_MODEL,
            "messages": [{"role": "user", "content": _PROMPT_TEMPLATE.format(text=text)}],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }
        response = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers=headers,
            json=payload,
            timeout=_REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        saida_bruta = response.json()["choices"][0]["message"]["content"]
        return _validar_enriquecimento(_extrair_json(saida_bruta), text)
