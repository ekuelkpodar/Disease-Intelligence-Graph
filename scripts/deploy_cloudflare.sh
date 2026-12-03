#!/usr/bin/env bash
# Publish the site to Cloudflare: the data bundle to an R2 bucket, the app to Pages. See docs/deploy.md first.
#
#   scripts/deploy_cloudflare.sh check   # size of the bundle and the local-only audit; changes nothing
#   scripts/deploy_cloudflare.sh data    # upload web/public/data to the R2 bucket
#   scripts/deploy_cloudflare.sh app     # build the app against the R2 data host and deploy it to Pages
#   scripts/deploy_cloudflare.sh all     # check, data, app (stops before any upload if the audit fails)
#
# Why two places: Pages allows 20,000 files of at most 25 MiB per site on the Free plan, and the bundle has one file
# per disease, gene and drug. Needs: node/npx (wrangler, logged in with `npx wrangler login`) and rclone with a
# remote for R2. Nothing here deletes the bucket or touches DNS.
set -euo pipefail

DOMAIN="${DIG_DOMAIN:-diseaseintelligencegraph.com}"
DATA_HOST="${DIG_DATA_HOST:-data.$DOMAIN}"
BUCKET="${DIG_R2_BUCKET:-dig-data}"
PROJECT="${DIG_PAGES_PROJECT:-disease-intelligence-graph}"
RCLONE_REMOTE="${DIG_RCLONE_REMOTE:-r2}"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATA="$ROOT/web/public/data"
DIST="$ROOT/web/dist"

check() {
  [ -f "$DATA/meta.json" ] || { echo "No data bundle at $DATA. Run 'make web' on the machine with data/ first." >&2; exit 1; }
  local files size big
  files=$(find "$DATA" -type f | wc -l | tr -d ' ')
  size=$(du -sh "$DATA" | cut -f1)
  big=$(find "$DATA" -type f -size +300M | wc -l | tr -d ' ')
  echo "Data bundle: $files files, $size, in $DATA"
  [ "$big" = "0" ] || echo "Note: $big file(s) over 300 MB; rclone uploads them in parts."
  echo "Bucket: $BUCKET (rclone remote '$RCLONE_REMOTE')   data host: https://$DATA_HOST   Pages project: $PROJECT"
  echo
  echo "Publishing the bundle redistributes every source in it. Auditing it for local-only sources (dig/web_audit.py):"
  local py="$ROOT/.venv/bin/python"; [ -x "$py" ] || py=python3
  (cd "$ROOT" && "$py" -m dig.web_audit "$DATA") || { echo "The audit did not pass. Nothing was uploaded." >&2; exit 1; }
}

data() {
  check
  command -v rclone >/dev/null || { echo "rclone is not installed (https://rclone.org/install/)." >&2; exit 1; }
  rclone listremotes | grep -qx "$RCLONE_REMOTE:" || { echo "No rclone remote '$RCLONE_REMOTE'. See docs/deploy.md, step 3." >&2; exit 1; }
  # sync: files no longer in the bundle are removed from the bucket, so the bucket never serves stale entity files.
  # The files are not content-hashed, so browsers revalidate after ten minutes.
  rclone sync "$DATA" "$RCLONE_REMOTE:$BUCKET" --transfers 32 --checkers 32 --fast-list --checksum \
    --header-upload "Cache-Control: public, max-age=600" --progress
  (cd "$ROOT/web" && npx --yes wrangler r2 bucket cors set "$BUCKET" --file "$ROOT/deploy/r2-cors.json")
  echo "Data uploaded. Check: curl -sI -H 'Origin: https://$DOMAIN' https://$DATA_HOST/meta.json"
}

app() {
  cd "$ROOT/web"
  npm ci
  VITE_DATA_BASE="https://$DATA_HOST/" npm run build
  rm -rf "$DIST/data"          # vite copies public/ into dist; the bundle is served from R2, not from Pages
  local n; n=$(find "$DIST" -type f | wc -l | tr -d ' ')
  echo "App build: $n files in $DIST (data excluded)"
  npx --yes wrangler pages deploy "$DIST" --project-name "$PROJECT" --branch main
}

case "${1:-}" in
  check) check ;;
  data) data ;;
  app) app ;;
  all) data; app ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac
