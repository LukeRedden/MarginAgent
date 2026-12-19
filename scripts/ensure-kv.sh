#!/usr/bin/env bash
# Finds (or creates) the Workers KV namespace that holds the dashboard data,
# writes its id into web/wrangler.toml, and prints it. Needs CLOUDFLARE_API_TOKEN
# and CLOUDFLARE_ACCOUNT_ID in the environment.
set -euo pipefail
: "${CLOUDFLARE_API_TOKEN:?CLOUDFLARE_API_TOKEN secret is missing}"
: "${CLOUDFLARE_ACCOUNT_ID:?CLOUDFLARE_ACCOUNT_ID secret is missing}"
TITLE="${KV_TITLE:-margin-hq-data}"
API="https://api.cloudflare.com/client/v4/accounts/${CLOUDFLARE_ACCOUNT_ID}/storage/kv/namespaces"
AUTH=(-H "Authorization: Bearer ${CLOUDFLARE_API_TOKEN}" -H "Content-Type: application/json")

list=$(curl -fsS "${AUTH[@]}" "${API}?per_page=100")
id=$(echo "$list" | jq -r --arg t "$TITLE" '.result[] | select(.title == $t) | .id' | head -n1)
if [ -z "$id" ]; then
  id=$(curl -fsS "${AUTH[@]}" -X POST "$API" --data "$(jq -n --arg t "$TITLE" '{title: $t}')" | jq -r '.result.id')
  echo "Created KV namespace $TITLE" >&2
fi
[ -n "$id" ] && [ "$id" != "null" ] || { echo "Could not find or create KV namespace" >&2; exit 1; }

toml="$(dirname "$0")/../web/wrangler.toml"
sed -i.bak "s/__KV_NAMESPACE_ID__/${id}/" "$toml" && rm -f "$toml.bak"
echo "$id"
