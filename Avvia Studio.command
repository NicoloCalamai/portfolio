#!/bin/zsh
# Doppio clic per aprire lo studio del portfolio (si apre nel browser). Per chiuderlo, chiudi questa finestra.
cd "$(dirname "$0")"

if ! command -v uv >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/uv" ]; then
  echo "Prima volta: installo uv, che gestisce Python e le librerie dello studio…"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
export PATH="$HOME/.local/bin:$PATH"

# scarica le modifiche fatte altrove (altro computer, correzioni al codice) prima di iniziare
git pull --rebase --autostash --quiet 2>/dev/null || echo "(non sono riuscito ad aggiornare da GitHub: continuo con la versione che c'è)"

uv run python -m studio
