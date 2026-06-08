# Stack 01 — Runtime e Performance

## Objetivo

Máxima performance para uma API Python I/O-bound com chamadas HTTP externas (LLM) e processamento de regex em CPU.

---

## Python 3.12 + uvloop + uvicorn

### Por quê Python 3.12?

- `asyncio` com menor overhead de tasks (~15% mais rápido que 3.11)
- GIL melhorado — menos contenção em workloads mistos CPU+IO
- `tomllib` nativo, `pathlib` mais rápido
- `typing` sem imports extras

### Por quê uvloop?

```
asyncio default (libuv wrapper): ~50k req/s simples
uvloop (Cython sobre libuv):     ~80k req/s (+60%)
```

uvloop substitui o event loop padrão do asyncio com implementação Cython sobre `libuv` (a mesma lib do Node.js). Drop-in replacement: uma linha.

```python
# main.py — ativado antes de qualquer import asyncio
import uvloop
uvloop.install()
```

### Por quê uvicorn?

- ASGI server; integra nativamente com FastAPI
- Workers: `--workers 1` dentro do container (escala horizontal via Docker/K8s)
- Config recomendada:

```bash
uvicorn app.main:app \
  --host 0.0.0.0 \
  --port 8001 \
  --loop uvloop \
  --http h11 \
  --no-access-log \
  --timeout-keep-alive 30
```

---

## FastAPI 0.115+ com orjson

### Serialização

`orjson` é 3–10× mais rápido que `json` padrão e suporta `datetime`, `UUID`, `bytes` nativamente.

```python
from fastapi.responses import ORJSONResponse

app = FastAPI(default_response_class=ORJSONResponse)
```

### Lifespan (ao invés de on_event deprecated)

```python
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    # startup: cria httpx client, compila regex
    app.state.http_client = httpx.AsyncClient(timeout=httpx.Timeout(15.0))
    app.state.regex_engine = RegexEngine()  # compila patterns uma vez
    yield
    # shutdown: fecha conexões
    await app.state.http_client.aclose()

app = FastAPI(lifespan=lifespan)
```

### Por que compilar regex no startup?

```python
# Ruim — compila a cada request
re.search(r'\bcnpj\b', text)

# Bom — compila uma vez, reutiliza
pattern = re.compile(r'\bcnpj\b', re.IGNORECASE)
pattern.search(text)  # objeto compilado cacheado pelo CPython internamente
```

No `RegexEngine.__init__()`, todos os ~40 padrões são compilados via `re.compile()` com `re.IGNORECASE | re.MULTILINE`. O objeto `RegexEngine` fica em `app.state`.

---

## httpx Async

Para a chamada LLM e para futuras chamadas:

```python
# Pool de conexões persistente (Connection Pooling)
client = httpx.AsyncClient(
    timeout=httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0),
    limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
)
```

`httpx.AsyncClient` reutiliza conexões TCP (HTTP/1.1 keep-alive, HTTP/2 multiplexing), reduzindo latência no handshake TLS para a API da LLM.

---

## Pydantic v2

- Validação ~20× mais rápida que v1 (core em Rust/PyO3)
- `model_validator(mode='before')` para normalização de entrada
- `model_config = ConfigDict(frozen=True)` em schemas de response (imutáveis)

---

## Middleware Stack

```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_methods=["POST"],
    allow_headers=["X-API-Key", "Content-Type"],
)
# Sem middleware pesado (sem session, sem auth JWT — API Key é header simples)
```

---

## Métricas de Performance Esperadas (hardware modesto)

| Cenário | Latência p50 | Latência p99 |
|---|---|---|
| `/checklist/validate` (puro Python) | < 5ms | < 20ms |
| `/triagem/analyze` — aprovado por regex | < 10ms | < 30ms |
| `/triagem/analyze` — zona cinza (LLM) | LLM_latency + 5ms | LLM_latency + 15ms |

> A latência da LLM domina quando chamada. Por isso o motor regex é projetado para resolver  
> ≥ 80% dos casos sem LLM.
