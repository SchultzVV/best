# ─────────────────────────────────────────────────────────────────────────────
# Stage 1 — Builder
# Instala dependências em ambiente isolado para manter a imagem final limpa
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.12-slim AS builder

WORKDIR /build

# Evita prompts interativos e melhora reprodutibilidade
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Instala compiladores apenas no builder (não na imagem final)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml .
RUN pip install --upgrade pip \
    && pip install --prefix=/install \
       fastapi[all]~=0.115 \
       uvicorn[standard]~=0.34 \
       uvloop~=0.21 \
       httpx~=0.28 \
       orjson~=3.10 \
       pydantic~=2.10 \
       pydantic-settings~=2.7


# ─────────────────────────────────────────────────────────────────────────────
# Stage 2 — Runtime
# Imagem final mínima: apenas o necessário para executar
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.12-slim AS runtime

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# Copia pacotes instalados do builder
COPY --from=builder /install /usr/local

# Copia código-fonte
COPY app/ ./app/

# Usuário não-root por segurança
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser
USER appuser

EXPOSE 8001

# --loop uvloop: usa uvloop como event loop (melhor performance)
# --workers 1: escala horizontal via Docker/K8s, não via múltiplos workers Uvicorn
# --no-access-log: reduz I/O em produção (use proxy/reverse-proxy para logs de acesso)
CMD ["uvicorn", "app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8001", \
     "--loop", "uvloop", \
     "--no-access-log", \
     "--timeout-keep-alive", "30"]
