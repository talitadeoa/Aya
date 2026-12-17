#!/bin/bash
# Para o backend da Aya que estiver ouvindo na porta local.
set -u

PORT="${AYA_PORT:-8888}"

PIDS="$(lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true)"

if [ -z "$PIDS" ]; then
  echo "A Aya não está rodando na porta $PORT."
  sleep 1
  exit 0
fi

# shellcheck disable=SC2086
kill $PIDS 2>/dev/null || true

TRIES=0
while [ "$TRIES" -lt 20 ]; do
  if ! lsof -tiTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Aya parada."
    sleep 1
    exit 0
  fi
  sleep 0.25
  TRIES=$((TRIES + 1))
done

# Se não encerrou com SIGTERM, força.
# shellcheck disable=SC2086
kill -9 $PIDS 2>/dev/null || true
echo "Aya encerrada à força."
sleep 1
