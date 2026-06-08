#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# test_container.sh — Testes de integração contra o container motor-triagem
#
# Uso:
#   ./tests/test_container.sh                      # usa defaults
#   ./tests/test_container.sh -u http://host:8001  # URL customizada
#   ./tests/test_container.sh -k minha-chave       # API Key customizada
#
# Pré-requisito: container rodando e acessível na URL informada.
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

# ── Defaults ─────────────────────────────────────────────────────────────────
BASE_URL="http://localhost:8001"
API_KEY="test-secret-key"

while getopts "u:k:" opt; do
  case $opt in
    u) BASE_URL="$OPTARG" ;;
    k) API_KEY="$OPTARG" ;;
    *) echo "Uso: $0 [-u base_url] [-k api_key]"; exit 1 ;;
  esac
done

# ── Helpers ───────────────────────────────────────────────────────────────────
PASS=0
FAIL=0

_green()  { printf '\033[0;32m%s\033[0m\n' "$*"; }
_red()    { printf '\033[0;31m%s\033[0m\n' "$*"; }
_yellow() { printf '\033[0;33m%s\033[0m\n' "$*"; }
_bold()   { printf '\033[1m%s\033[0m\n' "$*"; }

pass() { _green "  ✓ $1"; PASS=$((PASS + 1)); }
fail() { _red   "  ✗ $1"; FAIL=$((FAIL + 1)); }

# Faz POST e retorna o body; armazena HTTP status em $HTTP_STATUS
post() {
  local path="$1" body="$2"
  shift 2
  RESPONSE=$(curl -s -w '\n__STATUS__%{http_code}' \
    -X POST "${BASE_URL}${path}" \
    -H "Content-Type: application/json" \
    "$@" \
    -d "$body")
  HTTP_STATUS=$(echo "$RESPONSE" | grep '__STATUS__' | sed 's/__STATUS__//')
  BODY=$(echo "$RESPONSE" | sed '/__STATUS__/d')
}

get() {
  local path="$1"
  shift
  RESPONSE=$(curl -s -w '\n__STATUS__%{http_code}' "${BASE_URL}${path}" "$@")
  HTTP_STATUS=$(echo "$RESPONSE" | grep '__STATUS__' | sed 's/__STATUS__//')
  BODY=$(echo "$RESPONSE" | sed '/__STATUS__/d')
}

assert_status() {
  local expected="$1" label="$2"
  if [[ "$HTTP_STATUS" == "$expected" ]]; then
    pass "$label (HTTP $HTTP_STATUS)"
  else
    fail "$label — esperado HTTP $expected, obtido $HTTP_STATUS"
    echo "    body: $BODY"
  fi
}

assert_json_field() {
  local field="$1" expected="$2" label="$3"
  local actual
  actual=$(echo "$BODY" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d$field)" 2>/dev/null || echo "__ERR__")
  if [[ "$actual" == "$expected" ]]; then
    pass "$label ($field == $expected)"
  else
    fail "$label — $field: esperado '$expected', obtido '$actual'"
    echo "    body: $BODY"
  fi
}

assert_json_contains() {
  local field="$1" substr="$2" label="$3"
  local actual
  actual=$(echo "$BODY" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d$field)" 2>/dev/null || echo "")
  if echo "$actual" | grep -q "$substr"; then
    pass "$label ($field contém '$substr')"
  else
    fail "$label — $field não contém '$substr'"
    echo "    valor obtido: $actual"
  fi
}

assert_json_len() {
  local field="$1" expected="$2" label="$3"
  local actual
  actual=$(echo "$BODY" | python3 -c "import sys,json; d=json.load(sys.stdin); print(len(d$field))" 2>/dev/null || echo "__ERR__")
  if [[ "$actual" == "$expected" ]]; then
    pass "$label (len($field) == $expected)"
  else
    fail "$label — len($field): esperado $expected, obtido $actual"
  fi
}

# ─────────────────────────────────────────────────────────────────────────────
# Aguarda container ficar pronto (até 15s)
# ─────────────────────────────────────────────────────────────────────────────
_bold "\nAguardando container em ${BASE_URL}..."
for i in $(seq 1 15); do
  if curl -sf "${BASE_URL}/health" > /dev/null 2>&1; then
    _green "  Container acessível após ${i}s\n"
    break
  fi
  if [[ $i -eq 15 ]]; then
    _red "  Container não respondeu em 15s — abortando."
    exit 1
  fi
  sleep 1
done

# ─────────────────────────────────────────────────────────────────────────────
# BLOCO 1 — Health
# ─────────────────────────────────────────────────────────────────────────────
_bold "[ 1/5 ] Health"

get "/health"
assert_status "200" "GET /health"
assert_json_field "['status']" "ok" "status ok"

# ─────────────────────────────────────────────────────────────────────────────
# BLOCO 2 — Autenticação
# ─────────────────────────────────────────────────────────────────────────────
_bold "\n[ 2/5 ] Autenticação"

post "/checklist/validate" '{}'
assert_status "401" "sem X-API-Key → 401"

post "/triagem/analyze" '{}' -H "X-API-Key: chave-errada"
assert_status "401" "key errada → 401"

post "/checklist/validate" '{}' -H "X-API-Key: ${API_KEY}"
assert_status "422" "key correta + body inválido → 422 (não 401)"

get "/docs"
assert_status "200" "GET /docs público"

# ─────────────────────────────────────────────────────────────────────────────
# BLOCO 3 — Checklist
# ─────────────────────────────────────────────────────────────────────────────
_bold "\n[ 3/5 ] Checklist"

# 3a — happy path: todos enviados
post "/checklist/validate" '{
  "solicitacao_id": "sol-docker-01",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "compartilha_dados_pessoais": false,
  "alocacao_mao_obra": false,
  "itens": [
    {"tipo_documento_id":"d1","nome":"Cartão CNPJ","obrigatorio":true,"status":"enviado"},
    {"tipo_documento_id":"d2","nome":"Contrato Social","obrigatorio":true,"status":"enviado"},
    {"tipo_documento_id":"d3","nome":"Proposta Comercial","obrigatorio":true,"status":"enviado"}
  ]
}' -H "X-API-Key: ${API_KEY}"
assert_status "200" "checklist happy path → 200"
assert_json_field "['aprovado']"     "True"  "todos enviados → aprovado"
assert_json_field "['pode_avancar']" "True"  "pode_avancar=True"
assert_json_field "['score_completude']" "100.0" "score 100"
assert_json_len   "['bloqueadores']" "0" "sem bloqueadores"

# 3b — item obrigatório pendente
post "/checklist/validate" '{
  "solicitacao_id": "sol-docker-02",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "compartilha_dados_pessoais": false,
  "alocacao_mao_obra": false,
  "itens": [
    {"tipo_documento_id":"d1","nome":"Cartão CNPJ","obrigatorio":true,"status":"enviado"},
    {"tipo_documento_id":"d2","nome":"Certidão CEIS","obrigatorio":true,"status":"pendente"}
  ]
}' -H "X-API-Key: ${API_KEY}"
assert_json_field "['aprovado']"      "False" "item pendente → não aprovado"
assert_json_field "['pode_avancar']"  "False" "não pode avançar"
assert_json_len   "['bloqueadores']"  "1"     "1 bloqueador"
assert_json_field "['bloqueadores'][0]['motivo']" "obrigatorio_pendente" "motivo correto"

# 3c — nao_aplicavel sem justificativa
post "/checklist/validate" '{
  "solicitacao_id": "sol-docker-03",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "compartilha_dados_pessoais": false,
  "alocacao_mao_obra": false,
  "itens": [
    {"tipo_documento_id":"d1","nome":"Procuração","obrigatorio":true,"status":"nao_aplicavel"}
  ]
}' -H "X-API-Key: ${API_KEY}"
assert_json_field "['bloqueadores'][0]['motivo']" "nao_aplicavel_sem_justificativa" "nao_aplicavel sem just → bloqueador"

# 3d — alerta LGPD
post "/checklist/validate" '{
  "solicitacao_id": "sol-docker-04",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "compartilha_dados_pessoais": true,
  "alocacao_mao_obra": false,
  "itens": [
    {"tipo_documento_id":"d1","nome":"Cartão CNPJ","obrigatorio":true,"status":"enviado"}
  ]
}' -H "X-API-Key: ${API_KEY}"
assert_json_contains "['alertas'][0]['tipo']" "dado_pessoal_sem_governanca" "alerta LGPD presente"

# 3e — payload arquivo tests/payload_checklist.json
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "${SCRIPT_DIR}/payload_checklist.json" ]]; then
  post "/checklist/validate" "$(cat "${SCRIPT_DIR}/payload_checklist.json")" -H "X-API-Key: ${API_KEY}"
  assert_status "200" "payload_checklist.json → 200"
  assert_json_field "['aprovado']" "False" "payload_checklist.json → não aprovado (doc pendente)"
fi

# ─────────────────────────────────────────────────────────────────────────────
# BLOCO 4 — Triagem (decisão por regex, sem LLM)
# ─────────────────────────────────────────────────────────────────────────────
_bold "\n[ 4/5 ] Triagem — motor regex"

# 4a — score alto → aprovado sem LLM
post "/triagem/analyze" '{
  "solicitacao_id": "sol-triagem-01",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "documentos": [{
    "tipo_documento_id":"d1",
    "nome":"Cartão CNPJ",
    "texto_extraido":"CNPJ ativo, situação cadastral ATIVA. Regular perante a Receita. Contrato social registrado. Certidão válida e vigente. FGTS em dia. Aprovado.",
    "observacao_acf":"Documento em conformidade.",
    "status_acf":"aprovado"
  }]
}' -H "X-API-Key: ${API_KEY}"
assert_status "200" "triagem score alto → 200"
assert_json_field "['decisao']"  "aprovado" "score alto → aprovado"
assert_json_field "['via_llm']"  "False"    "aprovado por regex, sem LLM"
assert_json_field "['disponivel']" "True"   "disponivel=True (compatibilidade NestJS)"
assert_json_contains "['flags_positivas']" "cnpj_presente" "flag cnpj_presente"

# 4b — bloqueio crítico (falência) → reprovado sem LLM
post "/triagem/analyze" '{
  "solicitacao_id": "sol-triagem-02",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "documentos": [{
    "tipo_documento_id":"d1",
    "nome":"Certidão",
    "texto_extraido":"A empresa encontra-se em falência declarada pelo juízo competente.",
    "observacao_acf":"",
    "status_acf":"pendente"
  }]
}' -H "X-API-Key: ${API_KEY}"
assert_json_field "['decisao']"  "reprovado" "falência → reprovado"
assert_json_field "['via_llm']"  "False"     "reprovado por regex, sem LLM"
assert_json_contains "['flags_negativas']" "em_falencia" "flag em_falencia"
assert_json_len   "['recomendacoes']" "1" "1 recomendação gerada"

# 4c — situação inapta → reprovado por bloqueio crítico
post "/triagem/analyze" '{
  "solicitacao_id": "sol-triagem-03",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "documentos": [{
    "tipo_documento_id":"d1",
    "nome":"Cartão CNPJ",
    "texto_extraido":"Situação cadastral: INAPTA na Receita Federal.",
    "observacao_acf":"",
    "status_acf":"pendente"
  }]
}' -H "X-API-Key: ${API_KEY}"
assert_json_field "['decisao']" "reprovado" "inapta → reprovado"

# 4d — documentos críticos populados quando flags negativas + pendentes
post "/triagem/analyze" '{
  "solicitacao_id": "sol-triagem-04",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "documentos": [
    {
      "tipo_documento_id":"d-pendente",
      "nome":"Certidão Vencida",
      "texto_extraido":"Documento vencido e cancelado.",
      "observacao_acf":"",
      "status_acf":"pendente"
    },
    {
      "tipo_documento_id":"d-aprovado",
      "nome":"Contrato Social",
      "texto_extraido":"contrato social registrado ativo",
      "observacao_acf":"",
      "status_acf":"aprovado"
    }
  ]
}' -H "X-API-Key: ${API_KEY}"
# doc pendente deve aparecer como crítico; aprovado não
CRITICOS=$(echo "$BODY" | python3 -c "import sys,json; d=json.load(sys.stdin); print([x['tipo_documento_id'] for x in d['documentos_criticos']])" 2>/dev/null)
if echo "$CRITICOS" | grep -q "d-pendente" && ! echo "$CRITICOS" | grep -q "d-aprovado"; then
  pass "documentos_criticos: pendente incluso, aprovado excluído" || true
else
  fail "documentos_criticos incorreto: $CRITICOS" || true
fi

# 4e — zona cinza: LLM (hsmart ou fallback) — nunca 500, via_llm=True, decisão válida
post "/triagem/analyze" '{
  "solicitacao_id": "sol-triagem-05",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "documentos": [{
    "tipo_documento_id":"d1",
    "nome":"Cartão CNPJ",
    "texto_extraido":"CNPJ presente. Documento vencido.",
    "observacao_acf":"",
    "status_acf":"pendente"
  }]
}' -H "X-API-Key: ${API_KEY}"
assert_status "200" "zona cinza → nunca 500"
assert_json_field "['via_llm']" "True" "zona cinza passou pelo LLM"
# confianca pode ser 0.0 (fallback) ou > 0 (LLM respondeu) — apenas valida range
CONF=$(echo "$BODY" | python3 -c "import sys,json; c=json.load(sys.stdin)['confianca']; print('ok' if 0.0 <= c <= 1.0 else 'fora')" 2>/dev/null)
if [[ "$CONF" == "ok" ]]; then
  pass "zona cinza: confiança em range [0,1]" || true
else
  fail "zona cinza: confiança fora do range" || true
fi
DECISAO_ZC=$(echo "$BODY" | python3 -c "import sys,json; print(json.load(sys.stdin)['decisao'])" 2>/dev/null)
if [[ "$DECISAO_ZC" == "aprovado" || "$DECISAO_ZC" == "reprovado" || "$DECISAO_ZC" == "pendente" ]]; then
  pass "zona cinza: decisão válida ('$DECISAO_ZC')" || true
else
  fail "zona cinza: decisão inválida '$DECISAO_ZC'" || true
fi

# 4f — payload arquivo tests/payload_triagem.json
if [[ -f "${SCRIPT_DIR}/payload_triagem.json" ]]; then
  post "/triagem/analyze" "$(cat "${SCRIPT_DIR}/payload_triagem.json")" -H "X-API-Key: ${API_KEY}"
  assert_status "200" "payload_triagem.json → 200"
  assert_json_field "['decisao']"  "aprovado" "payload_triagem.json → aprovado"
  assert_json_field "['via_llm']"  "False"    "payload_triagem.json → sem LLM"
fi

# ─────────────────────────────────────────────────────────────────────────────
# BLOCO 5 — Smoke de OpenAPI
# ─────────────────────────────────────────────────────────────────────────────
_bold "\n[ 5/5 ] OpenAPI schema"

get "/openapi.json"
assert_status "200" "GET /openapi.json → 200"
assert_json_contains "['info']['title']" "Motor" "título correto no schema"

# ─────────────────────────────────────────────────────────────────────────────
# Resultado final
# ─────────────────────────────────────────────────────────────────────────────
echo ""
_bold "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
TOTAL=$((PASS + FAIL))
if [[ $FAIL -eq 0 ]]; then
  _green "  RESULTADO: ${PASS}/${TOTAL} testes passaram"
  _bold  "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  exit 0
else
  _red   "  RESULTADO: ${FAIL} FALHA(S) em ${TOTAL} testes (${PASS} passaram)"
  _bold  "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  exit 1
fi
