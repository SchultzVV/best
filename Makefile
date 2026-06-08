IMAGE  := motor-triagem
TAG    := latest
PORT   := 8001

# Chave padrão para testes locais — sobrescreva com: make run API_KEY=outra-chave
API_KEY       ?= dev-secret-key
LLM_PROVIDER  ?= hsmart
LLM_API_KEY   ?=
LLM_MODEL     ?=
HSMART_URL    ?= http://localhost:5005

.PHONY: build run run-hsmart run-gemini stop logs test test-checklist test-triagem test-auth health clean \
        pytest pytest-v pytest-cov

## ── Docker ────────────────────────────────────────────────────────────────────

build:                          ## Constrói a imagem Docker (multi-stage)
	docker build --target runtime -t $(IMAGE):$(TAG) .

run: build                      ## Sobe o container (padrão: hsmart)
	-docker stop $(IMAGE) 2>/dev/null
	-docker rm $(IMAGE) 2>/dev/null
	docker run -d --rm \
		--name $(IMAGE) \
		-p $(PORT):8001 \
		--add-host=host.docker.internal:host-gateway \
		-e API_KEY=$(API_KEY) \
		-e LLM_PROVIDER=$(LLM_PROVIDER) \
		-e LLM_API_KEY=$(LLM_API_KEY) \
		-e LLM_MODEL=$(LLM_MODEL) \
		-e HSMART_URL=$(HSMART_URL) \
		$(IMAGE):$(TAG)
	@echo "Aguardando startup..."
	@sleep 2
	@$(MAKE) health

run-hsmart: build               ## Sobe com hsmart local (http://host.docker.internal:5005)
	@$(MAKE) run LLM_PROVIDER=hsmart HSMART_URL=http://host.docker.internal:5005 LLM_API_KEY=

run-gemini: build               ## Sobe com Gemini (requer LLM_API_KEY=AIza...)
	@$(MAKE) run LLM_PROVIDER=gemini LLM_MODEL=gemini-2.0-flash

stop:                           ## Para e remove o container
	docker stop $(IMAGE) 2>/dev/null || true

logs:                           ## Tail dos logs do container
	docker logs -f $(IMAGE)

health:                         ## Verifica se a API está respondendo
	@curl -s http://localhost:$(PORT)/health | python3 -m json.tool

## ── Testes via curl ───────────────────────────────────────────────────────────

test: test-checklist test-triagem   ## Roda todos os testes

test-checklist:                 ## Testa POST /checklist/validate
	@echo "\n━━━ POST /checklist/validate ━━━"
	@curl -s -X POST http://localhost:$(PORT)/checklist/validate \
		-H "Content-Type: application/json" \
		-H "X-API-Key: $(API_KEY)" \
		-d @tests/payload_checklist.json | python3 -m json.tool

test-triagem:                   ## Testa POST /triagem/analyze (deve decidir por regex, sem LLM)
	@echo "\n━━━ POST /triagem/analyze ━━━"
	@curl -s -X POST http://localhost:$(PORT)/triagem/analyze \
		-H "Content-Type: application/json" \
		-H "X-API-Key: $(API_KEY)" \
		-d @tests/payload_triagem.json | python3 -m json.tool

test-auth:                      ## Testa que 401 é retornado sem API Key
	@echo "\n━━━ 401 sem API Key ━━━"
	@curl -s -o /dev/null -w "HTTP %{http_code}\n" \
		-X POST http://localhost:$(PORT)/checklist/validate \
		-H "Content-Type: application/json" \
		-d '{}'

## ── Utilitários ──────────────────────────────────────────────────────────────

clean: stop                     ## Para container e remove imagem
	docker rmi $(IMAGE):$(TAG) 2>/dev/null || true

compose-up:                     ## Sobe via docker-compose (usa .env)
	docker compose up -d --build

compose-down:                   ## Derruba o docker-compose
	docker compose down

## ── Testes unitários (pytest, sem Docker) ────────────────────────────────────

pytest:                         ## Roda toda a suite pytest (mock de LLM, sem Docker)
	API_KEY=test-secret-key \
	LLM_PROVIDER=gemini \
	LLM_API_KEY=fake-key \
	python -m pytest tests/ -q

pytest-v:                       ## Pytest verboso com nomes dos testes
	API_KEY=test-secret-key \
	LLM_PROVIDER=gemini \
	LLM_API_KEY=fake-key \
	python -m pytest tests/ -v

pytest-cov:                     ## Pytest com relatório de cobertura
	API_KEY=test-secret-key \
	LLM_PROVIDER=gemini \
	LLM_API_KEY=fake-key \
	python -m pytest tests/ --cov=app --cov-report=term-missing -q

test-container:                 ## Testes de integração contra o container (requer container up)
	@bash tests/test_container.sh

test-container-url:             ## Testes contra URL/key customizadas: make test-container-url URL=http://... KEY=...
	@bash tests/test_container.sh -u $(URL) -k $(KEY)

demo:                           ## Demo interativa de input/output de cada endpoint
	@bash tests/demo_endpoints.sh

demo-pause:                     ## Demo com pausa entre cenários (pressiona ENTER para avançar)
	@bash tests/demo_endpoints.sh -p
