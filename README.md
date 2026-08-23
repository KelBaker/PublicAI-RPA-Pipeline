# 🏛️ Classificador de Licitações Públicas

Pipeline que coleta licitações publicadas no **PNCP** (Portal Nacional de Contratações Públicas — API oficial do governo federal), classifica cada uma com um **LLM** (categoria, resumo e nível de risco) e armazena o resultado num banco de dados, pronto para consulta via API, orquestração automatizada ou um **dashboard web** (Streamlit) filtrável.

## 🧩 Como funciona

```
┌─────────────────┐     ┌──────────────────┐     ┌──────────────────┐
│  1. Coleta        │     │  2. Enriquecimento │     │  3. Persistência   │
│                   │     │     com IA         │     │                    │
│  app/rpa/scraper  │────▶│  app/ai/           │────▶│  app/database/     │
│  .py              │     │  llm_service.py    │     │  repository.py     │
│                   │     │                     │     │                    │
│  Busca licitações │     │  Classifica         │     │  Salva no banco,   │
│  publicadas no    │     │  categoria, resumo  │     │  ignorando         │
│  PNCP num período │     │  e risco via LLM    │     │  duplicatas        │
└─────────────────┘     └──────────────────┘     └──────────────────┘
```

Tudo isso é orquestrado por `app/services/orchestrator.py`, exposto via API REST (`app/api/main.py`) e pode ser disparado manualmente (`scripts/run.py`) ou agendado (workflow do n8n incluso).

**Resiliência:**
- Se o LLM falhar ou devolver algo fora do formato esperado, o item é salvo com uma classificação padrão (`unclassified` / `UNKNOWN`) em vez de derrubar o pipeline inteiro — e fica marcado como **pendente**: uma execução futura tenta classificá-lo de novo automaticamente, em vez de ficar preso nesse estado para sempre (contado em `"reclassificadas"` quando isso acontece com sucesso).
- Se a consulta ao PNCP falhar numa página, tenta de novo uma vez antes de desistir. Se a falha persistir **depois** de já ter páginas coletadas com sucesso, a coleta para ali e devolve o que já tinha (sinalizado como `"coleta_truncada": true` e com o motivo em `"erro_parcial_na_coleta"`) em vez de descartar todo o progresso. O mesmo aviso acontece se a API devolver uma página vazia antes do número de páginas que ela própria informou (paginação inconsistente). Só levanta erro (`{"erro": "..."}"`) quando nem a primeira página funciona.
- Um item que não vem como um objeto válido, ou sem `numeroControlePNCP` (não dá para deduplicar com segurança sem essa chave), é contado em `"itens_invalidos"` e pulado — sem derrubar o processamento dos itens seguintes, e sem ser confundido com uma duplicata de outro item que também esteja sem essa chave.
- Um item com dado incompleto mas recuperável (ex.: nome do órgão ausente ou nulo) usa um valor padrão e segue processado normalmente.
- Todo campo de texto com tamanho fixo no banco (número de controle, órgão, data de publicação, categoria, nível de risco) é truncado para caber na coluna antes de salvar — importante em Postgres (produção), que rejeita valores maiores que a coluna com um erro que o SQLite (usado em dev) não reproduz. Qualquer falha ao gravar mesmo assim é capturada, logada e contada separadamente (`"falhas_ao_salvar"`, distinto de `"duplicadas"`) em vez de derrubar o item seguinte.
- Itens já classificados com sucesso são pulados **antes** de chamar o LLM — reexecutar o pipeline sobre um período que se sobrepõe ao anterior não reclassifica (e não gasta cota/dinheiro em) o que já foi processado.

**Sobre a coleta ser completa:** por padrão, `buscar_contratacoes` **não tem limite de páginas** — coleta tudo que a API tiver disponível no período pedido. É possível limitar via `max_paginas` (CLI: `--max-paginas`, API: `?max_paginas=`) para testes rápidos; quando isso corta a coleta antes do fim, o resultado sinaliza explicitamente com `"coleta_truncada": true` e `"total_disponivel_no_periodo"`, em vez de devolver uma fração dos dados sem avisar.

## 🤖 LLM: três provedores, um só código de chamada

| Provedor | Custo | Onde roda | Quando usar |
|---|---|---|---|
| **Ollama** (padrão) | Grátis | Local, na sua máquina | Dado sensível não sai da infraestrutura; sem limite de requisição |
| **Groq** | Grátis (14.400 req/dia) | Cloud | Testar/demonstrar sem instalar nada — só uma API key |
| **OpenAI** | Pago | Cloud | Fallback, caso precise de outro modelo |

Troca de provedor é só variável de ambiente (`LLM_PROVIDER=ollama|groq|openai`) — nenhuma mudança de código. O Groq roda o **`openai/gpt-oss-120b`** por padrão, o modelo de peso aberto da própria OpenAI (120B parâmetros, com raciocínio passo a passo antes de responder), então dá pra ter classificação de boa qualidade sem custo e sem instalar nada localmente. O catálogo de modelos do Groq muda com frequência — confira o disponível na sua conta em [console.groq.com/docs/models](https://console.groq.com/docs/models) antes de trocar.

A resposta do modelo é sempre validada: o prompt pede um JSON (`category`, `summary`, `risk_level`), o código extrai e valida esse JSON antes de usar — se o modelo devolver algo mal formatado, cai automaticamente no fallback seguro em vez de quebrar ou salvar lixo no banco.

**Sobre o `risk_level`:** é um indicador de **triagem inicial** baseado só no texto do objeto da contratação (o prompt já orienta o modelo a preferir `MEDIUM` na dúvida em vez de `HIGH`), não uma auditoria validada. Serve para priorizar o que revisar primeiro, não para decisão automática sem revisão humana.

## 🚀 Como rodar

```bash
git clone https://github.com/KelBaker/classificador-licitacoes-publicas.git
cd classificador-licitacoes-publicas
python -m venv venv
venv\Scripts\activate        # Windows
pip install -r requirements.txt

copy .env.example .env
```

Por padrão, o banco é **SQLite local** (`data/pipeline.db`) — não precisa subir nenhum servidor de banco para testar.

### Rodar o pipeline direto (CLI)

```bash
python scripts/run.py --dias 1                    # coleta tudo do último dia (sem limite de páginas)
python scripts/run.py --dias 1 --max-paginas 5     # limita a coleta, útil para testar rápido
```

Busca as licitações publicadas no período e classifica cada uma. Sem `.env` configurado (ou sem Ollama/Groq disponíveis), o pipeline ainda roda e salva tudo — só com classificação `unclassified`/`UNKNOWN` em vez de real.

⚠️ Sem `--max-paginas`, um único dia pode ter milhares de contratações dependendo da modalidade escolhida (a modalidade padrão, código `8` = "Dispensa de Licitação", costuma ter volume alto). Rodar sem limite chama o LLM uma vez por item coletado — em volume grande, isso é lento e, com um provedor pago, tem custo. Para explorar o projeto, comece com `--max-paginas` baixo.

### Rodar como API

```bash
uvicorn app.api.main:app --reload
```

- `POST /pipeline/executar?dias=1&max_paginas=5` — dispara o pipeline
- `GET /contratacoes?limite=50` — lista os últimos resultados salvos
- `GET /` — health check

### Rodar os testes

```bash
pip install -r requirements-dev.txt
pytest -v
```

Os testes cobrem a extração/validação do JSON devolvido pelo LLM, a deduplicação/reclassificação no banco, a paginação/retry/tratamento de erro da coleta, a lógica de orquestração (ordem dedup-antes-do-LLM, fallback de LLM, item malformado, truncamento de campos), e os endpoints da API (validação de parâmetros, erro sem vazar detalhe interno) — tudo com chamadas de rede mockadas, sem depender da API real do PNCP nem de um LLM configurado.

### Ativar classificação real com Groq (recomendado para testar rápido)

1. Gere uma chave grátis em [console.groq.com/keys](https://console.groq.com/keys)
2. No `.env`: `LLM_PROVIDER=groq` e `GROQ_API_KEY=sua_chave`

### Rodar o dashboard (visualização e filtro dos resultados)

```bash
# num terminal
uvicorn app.api.main:app --reload

# em outro terminal
streamlit run dashboard.py
```

Abre sozinho em `http://localhost:8501`. É uma interface web (Streamlit, 100% Python, sem HTML/CSS/JS escrito à mão) que consome a mesma API acima — não acessa o banco direto. Nela dá pra:

- Ver as contratações numa tabela filtrável por categoria e nível de risco, com os itens `HIGH`/`MEDIUM` destacados visualmente
- Ver métricas (total, contagem por risco, valor total) que respeitam o filtro aplicado
- Disparar o pipeline direto da tela, sem precisar do terminal

Configurável via `.env`: `API_BASE_URL` (padrão `http://127.0.0.1:8000`) e `DASHBOARD_CACHE_TTL` (segundos de cache dos dados, padrão 30).

**Limitação conhecida:** o `docker/Dockerfile` hoje empacota só a API — o dashboard não tem história de deploy em container ainda (rodar `streamlit run` dentro do Docker seria o próximo passo natural, mas exigiria expor uma segunda porta/serviço).

## ⏱️ Orquestração com n8n

`n8n/workflow.json` contém um workflow pronto para importar no n8n: um gatilho agendado (a cada 24h) chamando `POST /pipeline/executar` na API. Simula como esse pipeline rodaria de forma automatizada e recorrente em produção, sem precisar de um cron script separado.

## 🐳 Docker

```bash
docker build -t classificador-licitacoes-publicas -f docker/Dockerfile .
docker run -p 8000:8000 --env-file .env classificador-licitacoes-publicas
```

## 🛠️ Stack

`Python` · `FastAPI` + `Uvicorn` (API) · `SQLAlchemy` (ORM, SQLite local / Postgres em produção via `DATABASE_URL`) · `requests` (cliente da API do PNCP e dos provedores de LLM) · `Ollama` / `Groq` / `OpenAI` (enriquecimento com IA) · `Streamlit` + `pandas` (dashboard) · `Docker` · `n8n` (orquestração)

## 📁 Estrutura do Projeto

```
classificador-licitacoes-publicas/
├── app/
│   ├── ai/
│   │   └── llm_service.py       # Classificação via LLM (ollama/groq/openai)
│   ├── api/
│   │   └── main.py              # API FastAPI
│   ├── core/
│   │   ├── config.py            # Configuração via variáveis de ambiente
│   │   └── logger.py            # Logging padronizado
│   ├── database/
│   │   ├── connection.py        # Engine SQLAlchemy
│   │   └── repository.py        # Modelo e operações de persistência
│   ├── rpa/
│   │   └── scraper.py           # Cliente da API do PNCP
│   └── services/
│       └── orchestrator.py      # Liga coleta -> IA -> persistência
├── docker/
│   └── Dockerfile
├── n8n/
│   └── workflow.json            # Workflow de agendamento pronto para importar
├── scripts/
│   └── run.py                   # Executa o pipeline via linha de comando
├── tests/                       # Testes automatizados (pytest), sem tocar rede
├── dashboard.py                 # Dashboard Streamlit (visualização e filtro)
├── requirements.txt
└── requirements-dev.txt         # + pytest, para rodar os testes
```

## ⚠️ Limitações conhecidas

- **Fonte de dados única**: hoje só coleta do PNCP. Adicionar outra fonte exigiria um novo módulo em `app/rpa/`, mas o restante do pipeline (IA, persistência, API) já está desacoplado o suficiente para reaproveitar.
- **Sem autenticação na API**: pensado para uso local/interno. Expor publicamente exigiria adicionar autenticação antes.
- **Deduplicação por chave, não por conteúdo**: contratações já salvas (mesmo `numero_controle_pncp`) são ignoradas em execuções futuras, não atualizadas — se o dado mudar no PNCP após a primeira coleta, a versão salva localmente fica desatualizada.
- **Sem paralelismo**: o enriquecimento via LLM é feito um item por vez, sequencialmente. Para o volume de teste (dezenas de itens) é aceitável; coletar milhares de itens sem `--max-paginas` e classificar todos vai ser lento com a implementação atual. Paralelizar as chamadas ao LLM é a otimização mais óbvia se isso virar um problema real.
- **Modalidade padrão (`8` = Dispensa de Licitação)** cobre contratações diretas de menor valor, não as de maior porte (Pregão, Concorrência). É só o valor padrão do `.env.example` — qualquer código de modalidade do PNCP pode ser usado via `--modalidade`/`?modalidade=`.

---

Desenvolvido por [Kelvin Henrique](https://github.com/KelBaker)
