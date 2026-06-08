# Motor de Triagem Documental

API Python dockerizada responsável pelas etapas de **Checklist** e **Triagem** do MVP de Solicitação de Contratos TOTVS.

Usa um motor **regex ponderado** para análise de qualidade documental, com fallback para **uma única chamada LLM** apenas em casos de zona cinza (score entre 30 e 70).

---

## Pré-requisitos

- Docker >= 24
- `make` (GNU Make)
- `curl` (para os testes)

---

## Início rápido

```bash
# 1. Construir imagem e subir container (usa chave de dev padrão)
make run

# 2. Rodar todos os testes
make test

# 3. Ver logs
make logs

# 4. Parar
make stop
```

---

## Comandos disponíveis

| Comando | O que faz |
|---|---|
| `make build` | Constrói a imagem Docker (multi-stage) |
| `make run` | Build + sobe o container na porta 8001 |
| `make stop` | Para e remove o container |
| `make logs` | Tail dos logs em tempo real |
| `make health` | Verifica se a API está respondendo |
| `make test` | Roda `test-checklist` + `test-triagem` |
| `make test-checklist` | Testa `POST /checklist/validate` |
| `make test-triagem` | Testa `POST /triagem/analyze` |
| `make test-auth` | Confirma que sem API Key retorna 401 |
| `make clean` | Para container e remove imagem |
| `make compose-up` | Sobe via `docker compose` (usa `.env`) |

### Usando sua LLM key em produção

```bash
make run API_KEY=minha-chave LLM_PROVIDER=openai LLM_API_KEY=sk-...
```

Ou copie `.env.example` para `.env` e use `make compose-up`.

---

## Endpoints

### `GET /health`
Sem autenticação.
```json
{ "status": "ok", "service": "motor-triagem" }
```

### `POST /checklist/validate`
Valida completude do checklist — 100% determinístico, sem LLM.

**Header:** `X-API-Key: <sua-chave>`

**Body:**
```json
{
  "solicitacao_id": "uuid",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "compartilha_dados_pessoais": false,
  "alocacao_mao_obra": false,
  "itens": [
    {
      "tipo_documento_id": "uuid",
      "nome": "Cartão CNPJ",
      "obrigatorio": true,
      "status": "enviado"
    }
  ]
}
```

**Resposta:**
```json
{
  "aprovado": false,
  "score_completude": 75.0,
  "total_itens": 4,
  "itens_completos": 3,
  "bloqueadores": [
    { "tipo_documento_id": "...", "nome": "Certidões negativas", "motivo": "obrigatorio_pendente" }
  ],
  "alertas": [],
  "pode_avancar": false
}
```

---

### `POST /triagem/analyze`
Analisa qualidade documental. Fluxo interno:

```
regex score >= 70  →  aprovado  (sem LLM)
regex score <= 30  →  reprovado (sem LLM)
30 < score < 70    →  1 chamada LLM → decisão estruturada
```

**Body:**
```json
{
  "solicitacao_id": "uuid",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "documentos": [
    {
      "tipo_documento_id": "uuid",
      "nome": "Cartão CNPJ",
      "texto_extraido": "CNPJ: 12.345.678/0001-90 SITUAÇÃO CADASTRAL: ATIVA",
      "observacao_acf": "CNPJ ativo e regular",
      "status_acf": "aprovado"
    }
  ]
}
```

**Resposta:**
```json
{
  "decisao": "aprovado",
  "score": 84.0,
  "via_llm": false,
  "confianca": 0.85,
  "justificativa": "Score 84.0/100 acima do limiar de aprovação...",
  "flags_positivas": ["cnpj_presente", "situacao_ativa", "certidao", "aprovacao_interna"],
  "flags_negativas": [],
  "documentos_criticos": [],
  "recomendacoes": []
}
```

---

## Variáveis de ambiente

| Variável | Obrigatória | Default | Descrição |
|---|---|---|---|
| `API_KEY` | Sim | — | Chave do header `X-API-Key` |
| `LLM_PROVIDER` | Não | `openai` | `openai` \| `groq` \| `anthropic` |
| `LLM_API_KEY` | Só na zona cinza | — | Chave do provider LLM |
| `LLM_MODEL` | Não | `gpt-4o-mini` | Modelo do provider |
| `LLM_TIMEOUT` | Não | `10` | Timeout em segundos |
| `THRESHOLD_APROVACAO` | Não | `70` | Score mínimo para aprovar sem LLM |
| `THRESHOLD_REPROVACAO` | Não | `30` | Score máximo para reprovar sem LLM |

---

## Integração com o backend principal

```python
async with httpx.AsyncClient(base_url="http://motor-triagem:8001") as client:
    # Checklist
    r = await client.post(
        "/checklist/validate",
        json=payload,
        headers={"X-API-Key": settings.TRIAGEM_API_KEY},
    )
    # Triagem
    r = await client.post(
        "/triagem/analyze",
        json=payload,
        headers={"X-API-Key": settings.TRIAGEM_API_KEY},
    )
```

No `docker-compose` do backend principal, adicione na mesma rede:
```yaml
services:
  motor-triagem:
    image: motor-triagem:latest
    environment:
      API_KEY: ${TRIAGEM_API_KEY}
      LLM_API_KEY: ${LLM_API_KEY}
```
