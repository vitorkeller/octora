# ---- Etapa 1: compila o frontend (React + Vite + TypeScript + Tailwind) ----
FROM node:22-slim AS web
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# O Vite grava a saída em ../app/web  ->  /build/app/web
RUN npm run build

# ---- Etapa 2: backend FastAPI que também serve o frontend compilado ----
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
	PYTHONUNBUFFERED=1 \
	WORK_DIR=/tmp/octora \
	PORT=8000

# ffmpeg (inclui ffprobe) valida e junta os arquivos; aria2 é opcional (downloader externo).
RUN apt-get update && \
	apt-get install -y --no-install-recommends ffmpeg aria2 ca-certificates && \
	rm -rf /var/lib/apt/lists/*

# Executa como usuário comum (sem privilégios de root).
RUN useradd --create-home --uid 1000 appuser

WORKDIR /code

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# O YouTube exige um runtime JavaScript (Node 22 ou mais novo) para o yt-dlp resolver os desafios do
# player. O Node da etapa 1 é copiado pronto, porque o do Debian é antigo demais (< 22).
COPY --from=web /usr/local/bin/node /usr/local/bin/node

COPY app ./app
COPY --from=web /build/app/web ./app/web

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
	CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '8000'))"

# A porta vem da variável PORT (padrão 8000), como exigem várias plataformas de hospedagem.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
