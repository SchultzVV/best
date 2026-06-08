#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# demo_endpoints.sh — Demonstração interativa dos endpoints do motor-triagem
#
# Mostra o payload enviado e a resposta de cada endpoint, cenário por cenário.
#
# Uso:
#   ./tests/demo_endpoints.sh                      # defaults
#   ./tests/demo_endpoints.sh -u http://host:8001
#   ./tests/demo_endpoints.sh -k minha-chave
#   ./tests/demo_endpoints.sh -p                   # modo paginado (pause entre cenários)
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

BASE_URL="http://localhost:8001"
API_KEY="test-secret-key"
PAUSE=0

while getopts "u:k:p" opt; do
  case $opt in
    u) BASE_URL="$OPTARG" ;;
    k) API_KEY="$OPTARG" ;;
    p) PAUSE=1 ;;
    *) echo "Uso: $0 [-u base_url] [-k api_key] [-p]"; exit 1 ;;
  esac
done

# ── Formatação ────────────────────────────────────────────────────────────────
RESET='\033[0m'
BOLD='\033[1m'
CYAN='\033[0;36m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
BLUE='\033[0;34m'
MAGENTA='\033[0;35m'
DIM='\033[2m'

hr()     { printf "${DIM}%s${RESET}\n" "────────────────────────────────────────────────────────"; }
title()  { echo; printf "${BOLD}${CYAN}▶  %s${RESET}\n" "$*"; hr; }
label()  { printf "${BOLD}${YELLOW}  %-12s${RESET} %s\n" "$1" "$2"; }
method() { printf "${BOLD}${MAGENTA}  %-6s${RESET}${BLUE}%s${RESET}\n" "$1" "$2"; }
inp()    { printf "${DIM}${YELLOW}  ┌─ INPUT ─────────────────────────────────────────────────${RESET}\n"; }
out()    { printf "${DIM}${GREEN}  ┌─ OUTPUT ────────────────────────────────────────────────${RESET}\n"; }
indent() { sed 's/^/  │  /'; }
endinp() { printf "${DIM}${YELLOW}  └─────────────────────────────────────────────────────────${RESET}\n"; }
endout() { printf "${DIM}${GREEN}  └─────────────────────────────────────────────────────────${RESET}\n"; }

# Detecta pretty-printer disponível
if command -v jq &>/dev/null; then
  pp() { jq '.'; }
elif command -v python3 &>/dev/null; then
  pp() { python3 -m json.tool; }
else
  pp() { cat; }
fi

pause_if_needed() {
  if [[ $PAUSE -eq 1 ]]; then
    echo
    read -r -p "  Pressione ENTER para o próximo cenário..." </dev/tty
  fi
}

# ── Helpers de request ────────────────────────────────────────────────────────
GET() {
  local path="$1" extra_args=("${@:2}")
  RESPONSE=$(curl -s -w '\n__STATUS__%{http_code}' \
    "${BASE_URL}${path}" "${extra_args[@]+"${extra_args[@]}"}")
  HTTP_STATUS=$(echo "$RESPONSE" | grep '__STATUS__' | sed 's/__STATUS__//')
  BODY=$(echo "$RESPONSE" | sed '/__STATUS__/d')
}

POST() {
  local path="$1" body="$2"; shift 2
  RESPONSE=$(curl -s -w '\n__STATUS__%{http_code}' \
    -X POST "${BASE_URL}${path}" \
    -H "Content-Type: application/json" \
    "$@" \
    -d "$body")
  HTTP_STATUS=$(echo "$RESPONSE" | grep '__STATUS__' | sed 's/__STATUS__//')
  BODY=$(echo "$RESPONSE" | sed '/__STATUS__/d')
}

show_scenario() {
  local num="$1" total="$2" name="$3"
  echo
  printf "${BOLD}${CYAN}━━  Cenário %s/%s — %s  ━━${RESET}\n" "$num" "$total" "$name"
}

# ── Aguarda container ─────────────────────────────────────────────────────────
echo
printf "${BOLD}Motor de Triagem Documental — Demo de Endpoints${RESET}\n"
printf "${DIM}  Base URL : %s${RESET}\n" "$BASE_URL"
printf "${DIM}  API Key  : %s${RESET}\n\n" "${API_KEY:0:8}..."

printf "Verificando container..."
for i in $(seq 1 15); do
  if curl -s "${BASE_URL}/health" &>/dev/null; then
    printf " ${GREEN}OK${RESET}\n\n"; break
  fi
  sleep 1
  if [[ $i -eq 15 ]]; then
    printf " ${BOLD}FALHOU${RESET} — container não acessível em %s\n" "$BASE_URL"
    exit 1
  fi
done

TOTAL=8

# ─────────────────────────────────────────────────────────────────────────────
# 1. Health
# ─────────────────────────────────────────────────────────────────────────────
show_scenario 1 $TOTAL "Health Check"
method "GET" "/health"
echo
label "Descrição:" "Endpoint público (sem auth). Verifica se o serviço está vivo."
echo
out
GET "/health"
echo "$BODY" | pp | indent
endout
label "HTTP Status:" "$HTTP_STATUS"

pause_if_needed

# ─────────────────────────────────────────────────────────────────────────────
# 2. Checklist — todos aprovados
# ─────────────────────────────────────────────────────────────────────────────
show_scenario 2 $TOTAL "Checklist — todos os documentos enviados"
method "POST" "/checklist/validate"
echo
label "Descrição:" "Checklist 100% completo — todos obrigatórios enviados, opcional nao_aplicavel com justificativa."

PAYLOAD_OK='{
  "solicitacao_id": "demo-001",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "compartilha_dados_pessoais": false,
  "alocacao_mao_obra": false,
  "itens": [
    {"tipo_documento_id": "d1", "nome": "Cartão CNPJ",        "obrigatorio": true,  "status": "enviado"},
    {"tipo_documento_id": "d2", "nome": "Contrato Social",     "obrigatorio": true,  "status": "enviado"},
    {"tipo_documento_id": "d3", "nome": "Proposta Comercial",  "obrigatorio": true,  "status": "enviado"},
    {"tipo_documento_id": "d4", "nome": "Procuração",          "obrigatorio": false, "status": "nao_aplicavel",
     "justificativa_nao_aplicavel": "Sócio-administrador assina diretamente"}
  ]
}'

inp
echo "$PAYLOAD_OK" | pp | indent
endinp
echo
out
POST "/checklist/validate" "$PAYLOAD_OK" -H "X-API-Key: $API_KEY"
echo "$BODY" | pp | indent
endout
label "HTTP Status:" "$HTTP_STATUS"

pause_if_needed

# ─────────────────────────────────────────────────────────────────────────────
# 3. Checklist — com bloqueadores
# ─────────────────────────────────────────────────────────────────────────────
show_scenario 3 $TOTAL "Checklist — com bloqueadores e alertas"
method "POST" "/checklist/validate"
echo
label "Descrição:" "Doc obrigatório pendente + nao_aplicavel sem justificativa + compartilha dados pessoais."

PAYLOAD_BLOCK='{
  "solicitacao_id": "demo-002",
  "tipo_fornecedor": "nacional",
  "segmento": "saude",
  "compartilha_dados_pessoais": true,
  "alocacao_mao_obra": true,
  "itens": [
    {"tipo_documento_id": "d1", "nome": "Cartão CNPJ",       "obrigatorio": true,  "status": "enviado"},
    {"tipo_documento_id": "d2", "nome": "Contrato Social",    "obrigatorio": true,  "status": "pendente"},
    {"tipo_documento_id": "d3", "nome": "Certidão Negativa",  "obrigatorio": true,  "status": "pendente",
     "observacao_analista": "Data de emissão vencida"},
    {"tipo_documento_id": "d4", "nome": "Procuração",         "obrigatorio": false, "status": "nao_aplicavel"}
  ]
}'

inp
echo "$PAYLOAD_BLOCK" | pp | indent
endinp
echo
out
POST "/checklist/validate" "$PAYLOAD_BLOCK" -H "X-API-Key: $API_KEY"
echo "$BODY" | pp | indent
endout
label "HTTP Status:" "$HTTP_STATUS"

pause_if_needed

# ─────────────────────────────────────────────────────────────────────────────
# 4. Triagem — score alto (aprovado por regex, sem LLM)
# ─────────────────────────────────────────────────────────────────────────────
show_scenario 4 $TOTAL "Triagem — score alto → aprovado por regex"
method "POST" "/triagem/analyze"
echo
label "Descrição:" "Documentos com CNPJ ativo, certidões regulares, proposta aprovada → score ≥ 70, LLM não chamado."

PAYLOAD_APROVADO='{
  "solicitacao_id": "demo-003",
  "tipo_fornecedor": "nacional",
  "segmento": "tecnologia",
  "compartilha_dados_pessoais": false,
  "alocacao_mao_obra": false,
  "documentos": [
    {
      "tipo_documento_id": "d1",
      "nome": "Cartão CNPJ",
      "texto_extraido": "CNPJ: 12.345.678/0001-90 SITUAÇÃO CADASTRAL: ATIVA DATA DE ABERTURA: 10/03/2015",
      "status_acf": "aprovado"
    },
    {
      "tipo_documento_id": "d2",
      "nome": "Contrato Social",
      "texto_extraido": "CONTRATO SOCIAL da empresa XYZ Tecnologia Ltda, registrado na Junta Comercial. Sócios signatários identificados.",
      "status_acf": "aprovado"
    },
    {
      "tipo_documento_id": "d3",
      "nome": "Certidão Negativa Federal",
      "texto_extraido": "Certidão Negativa de Débitos. Situação: REGULAR. Válida até 31/12/2026.",
      "status_acf": "aprovado"
    }
  ]
}'

inp
echo "$PAYLOAD_APROVADO" | pp | indent
endinp
echo
out
POST "/triagem/analyze" "$PAYLOAD_APROVADO" -H "X-API-Key: $API_KEY"
echo "$BODY" | pp | indent
endout
label "HTTP Status:" "$HTTP_STATUS"

pause_if_needed

# ─────────────────────────────────────────────────────────────────────────────
# 5. Triagem — score baixo (reprovado por regex, sem LLM)
# ─────────────────────────────────────────────────────────────────────────────
show_scenario 5 $TOTAL "Triagem — score baixo → reprovado por regex"
method "POST" "/triagem/analyze"
echo
label "Descrição:" "Documento menciona falência e situação irregular → score ≤ 30, reprovado sem chamar LLM."

PAYLOAD_REPROVADO='{
  "solicitacao_id": "demo-004",
  "tipo_fornecedor": "nacional",
  "segmento": "logistica",
  "compartilha_dados_pessoais": false,
  "alocacao_mao_obra": false,
  "documentos": [
    {
      "tipo_documento_id": "d1",
      "nome": "Cartão CNPJ",
      "texto_extraido": "CNPJ: 99.888.777/0001-11 SITUAÇÃO CADASTRAL: INAPTA MOTIVO: OMISSÃO DE DECLARAÇÕES",
      "status_acf": "reprovado",
      "observacao_acf": "CNPJ com situação irregular junto à Receita Federal"
    },
    {
      "tipo_documento_id": "d2",
      "nome": "Certidão de Falência",
      "texto_extraido": "Certifica que a empresa ABC Logística Ltda possui processo de falência decretada em 15/02/2025. Processo número 1234/2025.",
      "status_acf": "reprovado",
      "observacao_acf": "Empresa em processo de falência"
    }
  ]
}'

inp
echo "$PAYLOAD_REPROVADO" | pp | indent
endinp
echo
out
POST "/triagem/analyze" "$PAYLOAD_REPROVADO" -H "X-API-Key: $API_KEY"
echo "$BODY" | pp | indent
endout
label "HTTP Status:" "$HTTP_STATUS"

pause_if_needed

# ─────────────────────────────────────────────────────────────────────────────
# 6. Triagem — zona cinza (LLM chamado, fallback se indisponível)
# ─────────────────────────────────────────────────────────────────────────────
show_scenario 6 $TOTAL "Triagem — zona cinza → via LLM (ou fallback)"
method "POST" "/triagem/analyze"
echo
label "Descrição:" "Score entre 30–70 → motor regex não decide, chama LLM. Se LLM indisponível, retorna confianca=0 e decisão conservadora."

PAYLOAD_ZONA_CINZA='{
  "solicitacao_id": "demo-005",
  "tipo_fornecedor": "nacional",
  "segmento": "consultoria",
  "compartilha_dados_pessoais": false,
  "alocacao_mao_obra": false,
  "documentos": [
    {
      "tipo_documento_id": "d1",
      "nome": "Cartão CNPJ",
      "texto_extraido": "CNPJ: 55.444.333/0001-22 SITUAÇÃO CADASTRAL: ATIVA",
      "status_acf": "pendente"
    },
    {
      "tipo_documento_id": "d2",
      "nome": "Proposta Comercial",
      "texto_extraido": "Proposta de consultoria estratégica. Valor: R$ 80.000,00.",
      "status_acf": "pendente",
      "observacao_acf": "Aguardando aprovação do gestor"
    }
  ]
}'

inp
echo "$PAYLOAD_ZONA_CINZA" | pp | indent
endinp
echo
out
POST "/triagem/analyze" "$PAYLOAD_ZONA_CINZA" -H "X-API-Key: $API_KEY"
echo "$BODY" | pp | indent
endout
label "HTTP Status:" "$HTTP_STATUS"

pause_if_needed

# ─────────────────────────────────────────────────────────────────────────────
# 7. Erro de autenticação
# ─────────────────────────────────────────────────────────────────────────────
show_scenario 7 $TOTAL "Autenticação — chave inválida → 401"
method "POST" "/checklist/validate"
echo
label "Descrição:" "Demonstração do erro de auth. Chave errada retorna 401 Unauthorized."

PAYLOAD_MINI='{"solicitacao_id":"x","tipo_fornecedor":"nacional","segmento":"ti","compartilha_dados_pessoais":false,"alocacao_mao_obra":false,"itens":[]}'

inp
echo '{"X-API-Key": "chave-errada"}' | pp | indent
endinp
echo
out
POST "/checklist/validate" "$PAYLOAD_MINI" -H "X-API-Key: chave-errada"
echo "$BODY" | pp | indent
endout
label "HTTP Status:" "$HTTP_STATUS"

pause_if_needed

# ─────────────────────────────────────────────────────────────────────────────
# 8. Payload real — arquivo payload_triagem.json
# ─────────────────────────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PAYLOAD_FILE="$SCRIPT_DIR/payload_triagem.json"

show_scenario 8 $TOTAL "Triagem — payload_triagem.json (arquivo real)"
method "POST" "/triagem/analyze"
echo
label "Descrição:" "Envia o arquivo payload_triagem.json completo — cenário real com 4 documentos aprovados."
echo
if [[ -f "$PAYLOAD_FILE" ]]; then
  inp
  cat "$PAYLOAD_FILE" | pp | indent
  endinp
  echo
  out
  POST "/triagem/analyze" "$(cat "$PAYLOAD_FILE")" -H "X-API-Key: $API_KEY"
  echo "$BODY" | pp | indent
  endout
  label "HTTP Status:" "$HTTP_STATUS"
else
  printf "  ${YELLOW}[aviso] %s não encontrado, pulando cenário.${RESET}\n" "$PAYLOAD_FILE"
fi

# ─────────────────────────────────────────────────────────────────────────────
# Resumo
# ─────────────────────────────────────────────────────────────────────────────
echo
printf "${DIM}%s${RESET}\n" "════════════════════════════════════════════════════════"
printf "${BOLD}  Demo concluída — %s cenários executados${RESET}\n" "$TOTAL"
printf "${DIM}  Base URL : %s${RESET}\n" "$BASE_URL"
printf "${DIM}  Docs     : %s/docs${RESET}\n" "$BASE_URL"
printf "${DIM}  Schema   : %s/openapi.json${RESET}\n" "$BASE_URL"
printf "${DIM}%s${RESET}\n" "════════════════════════════════════════════════════════"
echo
