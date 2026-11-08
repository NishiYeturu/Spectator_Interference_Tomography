#!/usr/bin/env bash
# Generate the platform's local secrets (tokens, checkpoint key, Grafana admin password) into a
# directory that is never committed (.gitignore covers deploy/**/.secrets). Existing files are
# kept, so tokens survive restarts.  Usage: scripts/local/make-secrets.sh deploy/compose/.secrets
set -euo pipefail
dir="${1:?usage: make-secrets.sh DIR}"
mkdir -p "$dir"
chmod 711 "$dir"   # traversable by the containers' users, not listable
for name in ingest-token operator-token webhook-token checkpoint-key gateway-admin-token grafana-admin-password; do
  f="$dir/$name"
  if [ ! -s "$f" ]; then
    python3 -c "import secrets; print(secrets.token_hex(24))" > "$f"
  fi
  chmod 644 "$f"   # read by the containers' non-root users; the directory itself is private
done
echo "secrets in $dir: $(ls "$dir" | tr '\n' ' ')"
