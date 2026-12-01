#!/bin/sh
# gaia-launcher.sh — entrada do motor self-contained dentro do Gaia.app.
#
# Vai para `Gaia.app/Contents/Resources/runtime/gaia` no bundle
# (`scripts/build-dmg.sh --self-contained`). O Python e o site-packages ficam
# ao lado (`runtime/python`), entao nada aqui aponta para o repo nem para o
# `.venv` de quem construiu: o bundle roda movido, sem instalacao previa.
#
# O `gaia` do PATH continua funcionando para quem tem o repo (`Abrir
# Gaia.command`); este script so existe para o app.

set -eu

AQUI=$(cd "$(dirname "$0")" && pwd)
PY="$AQUI/python/bin/python3"

if [ ! -x "$PY" ]; then
    echo "runtime ausente: $PY" >&2
    echo "o bundle foi montado sem --self-contained? rode scripts/build-dmg.sh" >&2
    exit 1
fi

# Primeira execucao numa maquina limpa: sem config o motor sobe com defaults e
# a pessoa nao tem onde por a chave do provedor. Criar o template e idempotente
# (nunca sobrescreve) e e o mesmo que `gaia config --init`.
CONFIG=${GAIA_CONFIG:-${HOME:-/tmp}/.config/gaia/config.toml}
if [ ! -f "$CONFIG" ]; then
    "$PY" -m gaia config --init >/dev/null 2>&1 || true
fi

exec "$PY" -m gaia "$@"
