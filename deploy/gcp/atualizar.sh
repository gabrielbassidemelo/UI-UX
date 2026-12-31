#!/usr/bin/env bash
# Atualiza o código desta máquina a partir do GitHub e reinicia o serviço.
# Não toca em data/ (banco, segredos, backups): o pacote baixado não contém essa pasta.
# Uso, como o usuário dono da pasta (não root):  ./deploy/gcp/atualizar.sh
set -euo pipefail
RAMO="${HEALTHMON_RAMO:-claude/garmin-cirqa-health-monitoring-2mpc9g}"
cd "$(dirname "$0")/../.."
[ -f docker-compose.yml ] || { echo "Pasta do healthmon não encontrada."; exit 1; }
TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT
echo "1/3 Baixando a versão nova..."
curl -fsSL "https://codeload.github.com/gabrielbassidemelo/UI-UX/tar.gz/refs/heads/$RAMO" -o "$TMP"
tar -tzf "$TMP" >/dev/null                      # pacote íntegro antes de mexer em qualquer arquivo
tar -xzf "$TMP" --strip-components=1
echo "2/3 Montando (leva alguns minutos)..."
docker compose build --quiet
echo "3/3 Reiniciando..."
docker compose up -d
echo "PRONTO: atualizado."
