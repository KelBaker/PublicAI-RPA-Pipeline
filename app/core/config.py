import os
from dotenv import load_dotenv

load_dotenv()

# Banco de dados. Padrão SQLite para rodar sem infraestrutura extra;
# em produção, aponte para um Postgres real (ex.: postgresql+psycopg2://...).
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./data/pipeline.db")

# PNCP (Portal Nacional de Contratações Públicas) - API pública, sem autenticação.
PNCP_BASE_URL = os.getenv("PNCP_BASE_URL", "https://pncp.gov.br/api/consulta/v1")
CODIGO_MODALIDADE_PADRAO = int(os.getenv("CODIGO_MODALIDADE_PADRAO", "8"))

# LLM usado para classificar/resumir cada contratação.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama")  # ollama | groq | openai

# ollama: modelo local, gratuito, o dado nunca sai da máquina.
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")

# groq: API cloud gratuita e rápida, sem precisar instalar nada localmente.
# O catálogo de modelos do Groq muda com frequência - confira os disponíveis
# na sua conta em https://console.groq.com/docs/models antes de trocar.
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

# openai: fallback pago, opcional.
LLM_API_KEY = os.getenv("LLM_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
