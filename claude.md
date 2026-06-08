# Motor de Triagem Documental — Guia Mestre para Claude

> **Escopo:** API Python externa e dockerizada responsável **exclusivamente** pelas etapas de  
> **Checklist** (validação de completude documental) e **Triagem** (análise de qualidade documental)  
> do MVP de Solicitação de Contratos TOTVS.

---

## 1. Identidade e Propósito

Esta API é um **microserviço especializado** que recebe dados do backend principal (FastAPI/MongoDB) e retorna decisões estruturadas. Não tem banco de dados próprio, não tem autenticação de usuário — apenas recebe payload, processa e responde.

### O que esta API FAZ

| Endpoint | Responsabilidade |
|---|---|
| `POST /checklist/validate` | Recebe o estado do checklist (lista de documentos + metadados) e retorna: completude, itens pendentes, bloqueadores, score de conformidade |
| `POST /triagem/analyze` | Executa análise de qualidade com motor regex ponderado; se score em zona cinza → dispara **uma única chamada LLM** para decisão final |

### O que esta API NÃO FAZ

- Não persiste nada (stateless)
- Não autentica usuários (usa API Key no header `X-API-Key`)
- Não envia e-mails
- Não acessa banco de dados externo
- Não faz múltiplas chamadas LLM (máximo 1 por request de triagem)

---

## 2. Arquitetura Interna

```
POST /checklist/validate
        │
        ▼
ChecklistService.validate()
        │
        ├─ Verifica itens obrigatórios presentes (status: enviado | nao_aplicavel)
        ├─ Calcula score de completude (0–100)
        ├─ Identifica bloqueadores (obrigatório + pendente)
        └─ Retorna ChecklistValidationResult

POST /triagem/analyze
        │
        ▼
TriagemService.analyze()
        │
        ├─ RegexEngine.score(documentos)   ← motor ponderado
        │       ├─ Aplica positive_patterns (peso positivo)
        │       ├─ Aplica negative_patterns (penalidade)
        │       └─ Retorna score + flags_encontradas
        │
        ├─ score >= THRESHOLD_APROVACAO  → aprovado sem LLM
        ├─ score <= THRESHOLD_REPROVACAO → reprovado sem LLM
        └─ zona cinza → LLMValidator.validate_once(context)
                │
                └─ Uma chamada structured output → decisão + justificativa
```

---

## 3. Motor Regex — Conceitos

### Palavras Ponderadas (Positivas)

Cada padrão regex tem um **peso** que representa a importância do artefato encontrado.

```python
POSITIVE_PATTERNS = [
    (r'\bcnpj\b',                    'cnpj_presente',       weight=10),
    (r'\bcontrato\s+social\b',        'contrato_social',     weight=10),
    (r'\bprocura[çc][aã]o\b',         'procuracao',          weight=6),
    (r'\bcertid[aã]o\b',             'certidao',            weight=8),
    (r'\bpropost[ao]\s+comercial\b',  'proposta_comercial',  weight=10),
    ...
]
```

### Palavras Negativas (Penalidades)

Padrões que **reduzem o score** ou **bloqueiam imediatamente** (critical=True).

```python
NEGATIVE_PATTERNS = [
    (r'\bvencid[ao]\b',          'documento_vencido',   penalty=-15, critical=False),
    (r'\birregular\b',           'situacao_irregular',  penalty=-10, critical=False),
    (r'\binapt[ao]\b',           'situacao_inapta',     penalty=-20, critical=True),
    (r'\bcancel[ae]d[ao]\b',     'cancelado',           penalty=-20, critical=True),
    (r'\bnul[ao]\b',             'documento_nulo',      penalty=-20, critical=True),
    ...
]
```

### Thresholds

```python
THRESHOLD_APROVACAO  = 70   # score >= 70 → aprovado direto
THRESHOLD_REPROVACAO = 30   # score <= 30 → reprovado direto
# zona cinza: 30 < score < 70 → LLM decide
```

---

## 4. Chamada LLM — Contrato Único

A LLM é chamada **no máximo uma vez por análise de triagem** e apenas na zona cinza.  
O prompt é estruturado, com saída JSON determinística via **structured outputs**.

### Provider

Configurável via `LLM_PROVIDER` env var. Suporta qualquer API OpenAI-compatible:
- `openai` → `gpt-4o-mini` (default, custo baixo, rápido)
- `groq` → `llama-3.3-70b-versatile` (ultra rápido, gratuito)
- `anthropic` → `claude-3-5-haiku-20241022`

### Contrato do Prompt

```
SYSTEM: Você é um especialista em conformidade documental para contratos corporativos.
        Analise o contexto fornecido e retorne uma decisão estruturada em JSON.

USER: Contexto de triagem:
      - Score calculado: {score}/100
      - Documentos analisados: {lista_documentos}
      - Flags encontradas: {flags}
      - Segmento: {segmento}
      - Tipo de fornecedor: {tipo_fornecedor}

      Retorne JSON: { "decisao": "aprovado"|"reprovado"|"pendente", "justificativa": str, "confianca": 0.0-1.0 }
```

---

## 5. Variáveis de Ambiente

```bash
# API
API_KEY=your-secret-key-here
PORT=8001

# LLM
LLM_PROVIDER=openai        # openai | groq | anthropic
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini      # override do modelo padrão
LLM_TIMEOUT=10             # segundos (default: 10)

# Thresholds (opcionais — usa defaults do código)
THRESHOLD_APROVACAO=70
THRESHOLD_REPROVACAO=30
```

---

## 6. Convenções de Código

| Regra | Padrão |
|---|---|
| Tipagem | Pydantic v2 — **obrigatória em tudo** |
| Async | Tudo async/await. Sem chamadas síncronas bloqueantes |
| JSON | `orjson` em todos os responses |
| Erros | `HTTPException` com `detail` estruturado (nunca string solta) |
| Logs | `structlog` — JSON lines, nível configurável por env |
| Imports | Relativos dentro do `app/`. Absolutos só para libs externas |
| Testes | `pytest-asyncio` + `httpx.AsyncClient` |

---

## 7. Estrutura de Arquivos

```
best/
├── claude.md                 ← este arquivo
├── stacks/
│   ├── 01-api-runtime.md    ← runtime, performance, FastAPI config
│   ├── 02-checklist-engine.md  ← motor de checklist
│   └── 03-triagem-llm.md    ← motor regex + LLM
├── app/
│   ├── main.py              ← app FastAPI, lifespan, middlewares
│   ├── config.py            ← settings Pydantic BaseSettings
│   ├── engines/
│   │   ├── regex_engine.py  ← motor regex ponderado
│   │   └── llm_validator.py ← cliente LLM único
│   ├── routers/
│   │   ├── checklist.py     ← POST /checklist/validate
│   │   └── triagem.py       ← POST /triagem/analyze
│   ├── schemas/
│   │   ├── checklist.py     ← Pydantic I/O do checklist
│   │   └── triagem.py       ← Pydantic I/O da triagem
│   └── services/
│       ├── checklist_service.py  ← lógica de negócio checklist
│       └── triagem_service.py    ← orquestra regex + LLM
├── Dockerfile               ← multi-stage, python:3.12-slim
├── docker-compose.yml
└── pyproject.toml
```

---

## 8. Integração com o Backend Principal

O backend principal (FastAPI/MongoDB) chama esta API via HTTP interno:

```python
# No backend principal — exemplo de chamada
async with httpx.AsyncClient(base_url=TRIAGEM_API_URL) as client:
    response = await client.post(
        "/triagem/analyze",
        json=payload.model_dump(),
        headers={"X-API-Key": TRIAGEM_API_KEY},
        timeout=15.0
    )
    result = TriagemAnalysisResult(**response.json())
```

---

## 9. Regras Invioláveis

1. **Máximo 1 chamada LLM por request** — nunca em loop, nunca em paralelo
2. **Stateless** — nenhum estado global mutável entre requests
3. **Determinismo primeiro** — regex decide quando possível; LLM é fallback
4. **Timeout agressivo na LLM** — default 10s, máximo 30s, nunca infinito
5. **Structured output** — LLM retorna JSON validado por Pydantic, nunca texto livre
6. **API Key obrigatória** — sem header `X-API-Key` válido → 401 imediato
