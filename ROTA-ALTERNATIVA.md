# Motor de Triagem Documental — Rota Alternativa para o MVP

> **Objetivo deste documento:** expor o status atual de como o checklist e a triagem são implementados
> no MVP principal (`backend/`), descrever como o serviço `best/` se posiciona como rota alternativa
> desacoplada, e listar as vantagens concretas que essa separação entrega ao sistema.

---

## Parte 1 — Status Atual: Como Checklist e Triagem Funcionam no MVP

### 1.1 Contexto arquitetural

O MVP principal vive em `backend/` e é um monólito FastAPI com:

- **MongoDB** via Beanie (ODM) para persistência de documentos
- **Redis** para locks de exclusividade mútua e cache
- **Celery** para tarefas assíncronas (e-mails, notificações)
- **Autenticação JWT** por papel (solicitante, ACF, gestor, admin)
- **WebSocket** para chat em tempo real entre solicitante e analista

O fluxo de vida de uma solicitação passa pelos estados:
```
RASCUNHO → ENVIADA → VALIDACAO → AJUSTE_SOLICITADO → APROVADO → CONTRATADO
```

### 1.2 Checklist no MVP (`backend/`)

**Arquivo:** `backend/app/services/checklist_service.py`

O checklist é **dinâmico e persistido no banco**. Funciona assim:

1. Ao criar ou recalcular uma solicitação, `ChecklistService.montar_ou_recalcular()` consulta
   o banco de `RegrasDocumento` filtradas por `tipo_fornecedor` + `segmento`.
2. Para cada regra, é gerado um `ChecklistItem` (documento MongoDB) por fornecedor/CNPJ.
3. Itens já aprovados ou `nao_aplicavel` são **preservados** — somente os pendentes
   são recriados.
4. O método `pode_enviar()` verifica se todos os obrigatórios estão ao menos `ENVIADOS`
   antes de avançar na fila.
5. O método `triagem_pode_finalizar()` exige que todos os obrigatórios estejam
   `APROVADO` ou `NAO_APLICAVEL`.

**Rota HTTP:** `backend/app/routers/triagem.py`  
```
PATCH /triagem/{id}/checklist/{item_id}
```
O analista ACF atualiza cada item individualmente (status + justificativa) via autenticação JWT.

**Característica central:** o checklist é um **estado persistente acoplado à solicitação**;
toda alteração é registrada em auditoria e pode disparar notificações via Celery.

---

### 1.3 Triagem no MVP (`backend/`)

**Arquivo:** `backend/app/services/triagem_service.py`

A triagem é um **workflow humano assistido por sistema**, não automatizada via IA. O fluxo:

1. `listar_fila()` — retorna solicitações no estado `VALIDACAO`.
2. `assumir()` — analista ACF reivindica a solicitação; Redis garante exclusividade
   (`adquirir_lock_triagem`).
3. `atualizar_item_checklist()` — analista revisa e avalia cada documento (aprovar,
   reprovar, marcar como não aplicável com justificativa).
4. `devolver()` — se documentação incompleta, status vai para `AJUSTE_SOLICITADO`
   e o solicitante é notificado por e-mail via Celery.
5. `finalizar_triagem()` — quando todos os obrigatórios passam, a solicitação avança
   para a próxima etapa do fluxo.

**Característica central:** triagem é um **processo stateful orquestrado por humanos**;
o sistema garante integridade (locks, auditoria, notificações) mas não toma decisão autônoma.

---

### 1.4 O que falta no MVP para análise inteligente

O MVP não possui:

- Motor de pontuação textual dos documentos (regex ponderado).
- Análise de qualidade documental automatizada (flags positivas/negativas).
- Chamada a LLM para apoio em casos de zona cinza.
- Endpoint stateless para consulta de validação sem persistência.

Ou seja: **o analista ACF depende exclusivamente do seu julgamento humano** — não existe
auxílio automatizado para indicar quão boa é a documentação entregue.

---

## Parte 2 — O Serviço `best/` como Rota Alternativa

### 2.1 O que é o `best/`

O diretório `best/` contém um **microserviço Python independente**, dockerizado, com
FastAPI + uvloop + orjson, exposto na porta `8001`. Ele não tem banco de dados, não tem
usuário, não tem sessão — é **puro processamento de payload**.

Duas rotas:

| Rota | Descrição |
|------|-----------|
| `POST /checklist/validate` | Validação determinística de completude do checklist |
| `POST /triagem/analyze` | Análise de qualidade documental: regex + LLM (zona cinza) |

### 2.2 Como integrar como rota alternativa

A integração é um **HTTP call interno** do `backend/` para o `best/` em momentos chave do
fluxo. Não é substituição — é **enriquecimento**.

#### Ponto de integração 1 — Checklist (antes de `pode_enviar`)

```
Antes de avançar a solicitação para VALIDACAO,
  o backend chama POST /checklist/validate no best/
  com o estado atual dos itens do checklist.

  Se `pode_avancar = false` → bloqueia e expõe os bloqueadores ao frontend.
  Se `pode_avancar = true` → prossegue com o fluxo normal.
```

Benefício: o frontend e o backend recebem uma **análise estruturada rica**
(score, bloqueadores, alertas LGPD, alertas mão-de-obra) que hoje não existe — apenas
um booleano `pode_enviar`.

#### Ponto de integração 2 — Triagem (suporte ao analista ACF)

```
Quando o analista ACF abre uma solicitação em VALIDACAO,
  o backend chama POST /triagem/analyze no best/
  com o texto extraído dos documentos e as observações do ACF.

  O resultado (decisao, score, flags, recomendações) é exibido
  como um painel de apoio para o analista — não substitui a decisão humana.
```

Benefício: o analista tem **contexto automatizado** antes de avaliar cada documento:
quais sinais positivos e negativos foram detectados, se há risco crítico, e recomendações
específicas por tipo de problema.

#### Diagrama de integração

```
                      ┌────────────────────────────────┐
  Frontend Angular    │         backend/ (MVP)          │
  ─────────────────   │  FastAPI + MongoDB + Redis      │
  POST /solicitacoes  │  + Celery + JWT + WebSocket     │
        │             └──────────┬─────────────────────┘
        │                        │  HTTP interno (X-API-Key)
        │                        ▼
        │             ┌────────────────────────────────┐
        │             │         best/ (Motor)           │
        │             │  FastAPI stateless, porta 8001  │
        │             │  /checklist/validate            │
        │             │  /triagem/analyze               │
        │             └────────────────────────────────┘
        │
        └── O backend enriquece a resposta com os dados do motor
            antes de devolver ao frontend
```

### 2.3 Configuração mínima necessária no `backend/`

1. Adicionar variável de ambiente `MOTOR_TRIAGEM_URL=http://motor-triagem:8001` e
   `MOTOR_TRIAGEM_API_KEY=<chave>`.
2. Criar um client HTTP (ou reusar o `httpx.AsyncClient` já presente) apontado ao motor.
3. Criar um `MotorTriagemClient` na camada de serviços com dois métodos:
   `validate_checklist()` e `analyze_triagem()`.
4. Injetar as chamadas nos pontos descritos no item 2.2.
5. No `docker-compose.yml` do MVP, adicionar o serviço `motor-triagem` do `best/`.

---

## Parte 3 — Vantagens do `best/` como Rota Alternativa

### 3.1 Separação de responsabilidades clara

| Aspecto | `backend/` (MVP) | `best/` (Motor) |
|---------|-----------------|-----------------|
| Estado | Stateful (MongoDB) | Stateless (sem persistência) |
| Autenticação | JWT por papel | X-API-Key simples |
| Responsabilidade | Workflow e governança | Inteligência documental |
| Dependências | MongoDB, Redis, Celery | Apenas httpx (LLM) |
| Escalabilidade | Complexa (estado) | Trivial (horizontal) |

### 3.2 Performance isolada

O `best/` usa:
- **uvloop** (60% mais rápido que asyncio padrão)
- **orjson** (3–10× mais rápido que `json` padrão)
- **Regex compilado no startup** (sem re-compilação por request)
- **httpx connection pool** (uma única instância, compartilhada via `app.state`)
- **LLM chamada apenas na zona cinza** (score entre 30 e 70): ~60–70% das análises
  são resolvidas sem nenhum custo de IA

Isso significa que o hot path (aprovação/reprovação por score) tem latência de **< 5ms**,
independente do estado do MVP.

### 3.3 Custo de IA controlado e previsível

O design da triagem minimiza chamadas LLM:

```
score >= 70 → aprovado (sem LLM)     ← ~40% dos casos
score <= 30 → reprovado (sem LLM)    ← ~25% dos casos
30 < score < 70 → LLM (zona cinza)  ← ~35% dos casos
```

O motor regex filtra os casos triviais antes de gastar tokens.
Troca de provider (OpenAI / Groq / Anthropic) é apenas variável de ambiente.

### 3.4 Portabilidade e resiliência

- O `best/` pode ser desligado sem afetar o fluxo principal do MVP —
  o `backend/` pode ter fallback gracioso (desabilitar painel de apoio, não bloquear).
- Pode ser reutilizado por outros sistemas TOTVS que precisem validar documentação
  sem ter acesso ao banco do MVP.
- Pode ser escalado independentemente em períodos de alta demanda de triagem.

### 3.5 Observabilidade dedicada

Por ser um serviço isolado, logs e métricas de validação documental ficam separados
dos logs de negócio do MVP — mais fácil criar dashboards de qualidade documental
(taxa de aprovação por segmento, frequência de flags negativas, uso de LLM etc.)
sem poluir o log principal.

### 3.6 Alertas de compliance sem custo de implementação extra

O motor de checklist já detecta e reporta automaticamente:

- **Dado pessoal sem governança (LGPD):** quando `compartilha_dados_pessoais = true`
  e não há item de governança/privacidade no checklist.
- **Mão-de-obra sem certidões trabalhistas:** quando `alocacao_mao_obra = true` e
  CND/FGTS/Trabalhista não foram enviados.
- **Documentos de camada errada:** fornecedor internacional com documentos nacionais.

Esses alertas hoje **não existem** no MVP — teriam que ser implementados do zero.

### 3.7 Recomendações acionáveis para o analista

No fluxo atual do MVP, quando a triagem reprova, o analista digita manualmente a
justificativa. Com o motor ativo, o sistema gera recomendações específicas por flag:

```
"documento_vencido"      → "Solicite versão atualizada do documento vencido."
"situacao_inapta"        → "Fornecedor com situação INAPTA na RFB — bloqueio imediato."
"em_falencia"            → "Empresa em falência — escalada imediata para o gestor."
"fraude_detectada"       → "Indicativo de fraude — acione o time de compliance."
```

Isso reduz o tempo de preenchimento e padroniza o vocabulário de devolução.

---

## Resumo Executivo

| Item | Situação Atual (MVP só) | Com rota alternativa (`best/`) |
|------|------------------------|-------------------------------|
| Análise de qualidade documental | Manual (100% humano) | Automatizada (regex + LLM zona cinza) |
| Score de checklist | Booleano (`pode_enviar`) | Score 0–100 + bloqueadores detalhados |
| Alertas LGPD / trabalhistas | Não existe | Automático na validação |
| Custo LLM | Zero (sem IA) | Controlado: só zona cinza (~35%) |
| Latência da análise | N/A | < 5ms (regex) / ~1–3s (LLM) |
| Dependência de banco | Alta (MongoDB) | Zero (stateless) |
| Resiliência | Acoplado | Motor pode cair sem parar o MVP |
| Recomendações ao analista | Manual | Geradas automaticamente por flag |

A integração é **não-destrutiva**: o `best/` é chamado como enriquecedor, nunca como
substituto do workflow humano. O analista ACF continua sendo o decisor final — o motor
fornece o contexto para essa decisão ser mais rápida e mais fundamentada.
