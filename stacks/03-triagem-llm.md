# Stack 03 — Motor de Triagem (Regex + LLM)

## Visão Geral

A triagem analisa a **qualidade** dos documentos entregues, não apenas a completude (isso é papel do checklist). O motor é dividido em dois estágios sequenciais:

```
Estágio 1 — RegexEngine (sempre executado)
    ↓ score + flags
Estágio 2 — LLMValidator (somente zona cinza)
    ↓ decisão estruturada
```

---

## Payload de Entrada (`TriagemAnalyzeRequest`)

```json
{
  "solicitacao_id": "uuid",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "compartilha_dados_pessoais": false,
  "alocacao_mao_obra": false,
  "documentos": [
    {
      "tipo_documento_id": "uuid",
      "nome": "Cartão CNPJ",
      "texto_extraido": "CNPJ: 12.345.678/0001-90 SITUAÇÃO CADASTRAL: ATIVA...",
      "observacao_acf": "Documento em ordem, CNPJ ativo",
      "status_acf": "aprovado | pendente | nao_aplicavel"
    }
  ],
  "observacao_geral": "Fornecedor com histórico anterior na empresa"
}
```

## Payload de Saída (`TriagemAnalysisResult`)

```json
{
  "decisao": "aprovado | reprovado | pendente",
  "score": 78.5,
  "via_llm": false,
  "confianca": 0.95,
  "justificativa": "Todos os documentos obrigatórios apresentam padrões de conformidade. CNPJ ativo, certidões válidas.",
  "flags_positivas": ["cnpj_presente", "certidao_valida", "contrato_social"],
  "flags_negativas": [],
  "documentos_criticos": [],
  "recomendacoes": []
}
```

---

## Motor Regex — Design Completo

### Padrões Positivos (pesados por importância)

| Padrão Regex | Flag | Peso | Justificativa |
|---|---|---|---|
| `\bcnpj\b` | `cnpj_presente` | 10 | Identificação fiscal obrigatória |
| `\bcontrato\s+social\b` | `contrato_social` | 10 | Constituição da empresa |
| `\bpropost[ao]\s+comercial\b` | `proposta_comercial` | 10 | Objeto do contrato |
| `\bcertid[aã]o` | `certidao` | 8 | Regularidade fiscal |
| `\bativ[ao]\b` | `situacao_ativa` | 8 | Situação cadastral ativa |
| `\bprocura[çc][aã]o\b` | `procuracao` | 6 | Representação legal |
| `\bconven[çc][aã]o\s+coletiva\b` | `convencao_coletiva` | 8 | Vínculo trabalhista |
| `\bfgts\b` | `fgts` | 7 | Regularidade trabalhista |
| `\btax\s*id\b` | `tax_id` | 10 | ID fiscal internacional |
| `\bestatus\s+social\b\|estatuto` | `estatuto_social` | 10 | Constituição (alternativa) |
| `\bválid[ao]\b\|vigente` | `documento_vigente` | 6 | Validade explícita |
| `\bassinado\b\|subscrit[ao]` | `assinatura_presente` | 5 | Documento assinado |
| `\bregistrad[ao]\b` | `registro_confirmado` | 4 | Registro em cartório/junta |
| `\baprovad[ao]\b` | `aprovacao_interna` | 6 | Aprovação do gestor |
| `\bregular\b` | `situacao_regular` | 7 | Regularidade explícita |

### Padrões Negativos (penalidades)

| Padrão Regex | Flag | Penalidade | Crítico? | Justificativa |
|---|---|---|---|---|
| `\bvencid[ao]\b` | `documento_vencido` | -15 | False | Documento expirado |
| `\birregular\b` | `situacao_irregular` | -10 | False | Irregularidade cadastral |
| `\binapt[ao]\b` | `situacao_inapta` | -20 | True | Situação INAPTA (RFB) |
| `\bcancel[ae]d[ao]\b` | `cancelado` | -20 | True | Documento cancelado |
| `\bnul[ao]\b` | `documento_nulo` | -20 | True | Documento sem validade |
| `\bsuspen[sd][ao]\b` | `suspenso` | -15 | True | Situação suspensa |
| `\bestado\s+de\s+falência\b\|falido` | `em_falencia` | -30 | True | Empresa em falência |
| `\binscrit[ao]\s+(?:na\s+)?divida\s+ativa\b` | `divida_ativa` | -15 | False | Fornecedor inscrito na Dívida Ativa (evita falso positivo em "Certidão Negativa de Dívida Ativa") |
| `\bdescont[ao]\b` | `descontinuado` | -10 | False | Produto/empresa descontinuado |
| `\bexpirad[ao]\b` | `expirado` | -15 | False | Sinônimo de vencido |
| `\bobsolet[ao]\b` | `obsoleto` | -8 | False | Documento desatualizado |
| `\birreconhecív[ae]l\b` | `ilegivel` | -10 | False | Documento ilegível |
| `\bfraud[ae]\b` | `fraude_detectada` | -30 | True | Indicativo de fraude |

---

## Algoritmo de Scoring

```python
def score(texto_completo: str, flags_acf: list[str]) -> tuple[float, list[str], list[str]]:
    """
    texto_completo: concatenação de texto_extraido + observacao_acf de todos os docs
    flags_acf: status_acf de cada documento (aprovado, pendente, nao_aplicavel)
    """
    score = 50.0  # base neutra
    flags_pos = []
    flags_neg = []
    bloqueio_critico = False

    for pattern, flag, weight in POSITIVE_PATTERNS:
        if pattern.search(texto_completo):
            score += weight
            flags_pos.append(flag)

    for pattern, flag, penalty, critical in NEGATIVE_PATTERNS:
        if pattern.search(texto_completo):
            score += penalty  # penalty é negativo
            flags_neg.append(flag)
            if critical:
                bloqueio_critico = True

    # Bônus por aprovações explícitas do ACF
    aprovados = flags_acf.count("aprovado")
    score += aprovados * 3

    # Score normalizado 0–100
    score = max(0.0, min(100.0, score))

    # Bloqueio crítico força reprovação independente do score
    if bloqueio_critico:
        score = min(score, 25.0)

    return round(score, 1), flags_pos, flags_neg
```

---

## Thresholds e Decisão

```
score >= 70  →  decisao = "aprovado",  via_llm = False
score <= 30  →  decisao = "reprovado", via_llm = False
30 < score < 70  →  LLM decide,        via_llm = True
```

---

## Chamada LLM — Único Ponto de Integração

### Provedor e Modelo

```python
# config.py
LLM_PROVIDER: str = "openai"      # openai | groq | anthropic
LLM_MODEL: str = "gpt-4o-mini"    # menor custo, latência ~500ms
LLM_API_KEY: str                   # via env
LLM_TIMEOUT: int = 10             # segundos
```

### Estrutura da Chamada

```python
async def validate_once(ctx: LLMContext, client: httpx.AsyncClient) -> LLMDecision:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user",   "content": _build_user_prompt(ctx)},
    ]
    response = await client.post(
        f"{base_url}/chat/completions",
        json={
            "model": settings.LLM_MODEL,
            "messages": messages,
            "response_format": {"type": "json_object"},
            "temperature": 0.1,   # quase determinístico
            "max_tokens": 300,    # resposta curta e estruturada
        },
        headers={"Authorization": f"Bearer {settings.LLM_API_KEY}"},
        timeout=settings.LLM_TIMEOUT,
    )
    raw = response.json()["choices"][0]["message"]["content"]
    return LLMDecision.model_validate_json(raw)
```

### Schema de Saída LLM (Pydantic)

```python
class LLMDecision(BaseModel):
    decisao: Literal["aprovado", "reprovado", "pendente"]
    justificativa: str = Field(max_length=500)
    confianca: float = Field(ge=0.0, le=1.0)
```

### Prompt do Sistema (imutável)

```
Você é um especialista em conformidade documental para contratos corporativos brasileiros.
Analise os dados fornecidos e retorne APENAS um JSON válido com três campos:
- "decisao": "aprovado", "reprovado" ou "pendente"
- "justificativa": string explicando a decisão (máximo 300 caracteres)  
- "confianca": número de 0.0 a 1.0 representando sua confiança na decisão

Critérios:
- "aprovado": documentos em ordem, situação cadastral regular, sem irregularidades críticas
- "reprovado": irregularidades graves, documentos vencidos/cancelados/inaptos
- "pendente": informações insuficientes para decisão definitiva — requer análise manual
```

---

## Fallback de Erro LLM

Se a chamada LLM falhar (timeout, erro de rede, JSON inválido):

```python
# Nunca propaga o erro para o cliente
# Retorna decisão conservadora baseada apenas no score
if score > 50:
    decisao = "pendente"   # não aprova sem LLM em zona cinza
else:
    decisao = "reprovado"
justificativa = "Análise automática incompleta — requer revisão manual"
via_llm = False
```

---

## Endpoint

```
POST /triagem/analyze
Headers: X-API-Key: {api_key}
Body: TriagemAnalyzeRequest (JSON)
Response: TriagemAnalysisResult (JSON)
Status codes: 200 OK | 401 Unauthorized | 422 Unprocessable Entity
```
