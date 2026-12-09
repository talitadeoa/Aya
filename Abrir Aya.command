#!/bin/zsh
REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
export AYA_CONFIG="$REPO_DIR/config/config.toml"
export AYA_DOTENV="$REPO_DIR/config/.env"
export AYA_DATA_DIR="$REPO_DIR/data"
cd "$REPO_DIR" || exit 1

# H5: num clone limpo o venv ainda nao existe. Instruir e' melhor que
# "no such file or directory" (o launcher de uso e' o do repo do perfil).
if [ ! -x "$REPO_DIR/.venv/bin/aya" ]; then
  echo "O ambiente ainda nao existe neste clone. Rode:"
  echo "  uv venv --python 3.12 .venv"
  echo '  uv pip install --python .venv/bin/python -e ".[dev]"'
  echo "Veja CONTRIBUTING.md para o resto."
  exit 1
fi

exec "$REPO_DIR/.venv/bin/aya" "$@"
