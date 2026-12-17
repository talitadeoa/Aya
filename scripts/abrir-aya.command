#!/bin/bash
# Abre a Aya no navegador; inicia o backend local se ele ainda não estiver rodando.
set -u

REPO="/Users/talitaaraujo/claude/Aya"
PORT="${AYA_PORT:-8888}"
URL="http://127.0.0.1:${PORT}"
LOG="$REPO/data/logs/serve.log"

open_browser() {
  if [ "${AYA_NO_OPEN:-0}" = "1" ]; then
    return 0
  fi
  open "$URL"
}

# Já está no ar? Só abre o navegador.
if curl -fsS --max-time 2 "$URL/api/health" >/dev/null 2>&1; then
  echo "Aya já está rodando em $URL"
  open_browser
  exit 0
fi

cd "$REPO/backend" || {
  echo "Pasta do backend não encontrada: $REPO/backend"
  read -r -p "Pressione Enter para fechar..."
  exit 1
}

if [ ! -x ".venv/bin/aya" ]; then
  echo "Ambiente Python da Aya não encontrado em $REPO/backend/.venv"
  echo "Rode uma vez o passo de instalação do README."
  read -r -p "Pressione Enter para fechar..."
  exit 1
fi

# Garante o frontend compilado na primeira vez.
if [ ! -f "$REPO/frontend/dist/index.html" ]; then
  echo "Frontend ainda não compilado; compilando agora..."
  if command -v npm >/dev/null 2>&1; then
    (cd "$REPO/frontend" && npm run build) || {
      echo "Falha ao compilar o frontend."
      read -r -p "Pressione Enter para fechar..."
      exit 1
    }
  else
    echo "Node/npm não encontrado para compilar o frontend."
    read -r -p "Pressione Enter para fechar..."
    exit 1
  fi
fi

mkdir -p "$REPO/data/logs"
echo "Iniciando a Aya em $URL ..."
nohup ./.venv/bin/aya serve >> "$LOG" 2>&1 </dev/null &
PID=$!
disown "$PID" 2>/dev/null || true

# Espera o servidor responder (até ~30s).
TRIES=0
while [ "$TRIES" -lt 60 ]; do
  if curl -fsS --max-time 1 "$URL/api/health" >/dev/null 2>&1; then
    echo "Aya pronta em $URL"
    open_browser
    exit 0
  fi
  sleep 0.5
  TRIES=$((TRIES + 1))
done

echo "A Aya não respondeu a tempo. Veja o log em:"
echo "  $LOG"
read -r -p "Pressione Enter para fechar..."
exit 1
