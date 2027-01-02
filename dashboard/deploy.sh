#!/usr/bin/env bash
# Puts this copy of the dashboard live: database changes first, then the pages, then a look at the live site.
# Run by .github/workflows/deploy-dashboard.yml after each merge to main. The repository is public, and so are its
# logs: nothing here may print the dashboard's address or the database id.
set -euo pipefail
cd "$(dirname "$0")"

stop() { echo "::error::$1"; exit 1; }
[ -n "${CLOUDFLARE_API_TOKEN:-}" ] || stop "DASHBOARD_DEPLOY_TOKEN is not set, so the dashboard was not updated. docs/dashboard-deploys.md says how to add it."
[ -n "${CLOUDFLARE_ACCOUNT_ID:-}" ] || stop "CLOUDFLARE_ACCOUNT_ID_PRANGON is not set, so the dashboard was not updated."
[ -n "${DASHBOARD_URL:-}" ] && [ -n "${ENGINE_TOKEN:-}" ] || stop "DASHBOARD_URL or ENGINE_TOKEN is not set, so the live site could not be checked. Nothing was updated."
site="${DASHBOARD_URL%/}"

# The real database id is looked up by name, so that it never has to be written in the repository
id=$(npx wrangler d1 list --json | node -e '
  const found = JSON.parse(require("fs").readFileSync(0, "utf8")).find((d) => d.name === "autopilot");
  if (found) console.log(found.uuid);') || stop "Cloudflare refused the token or the account id. Nothing was updated."
[ -n "$id" ] || stop "This Cloudflare account has no database called autopilot. Nothing was updated."
echo "::add-mask::$id"
trap 'rm -f wrangler.live.toml' EXIT
sed "s/00000000-0000-0000-0000-000000000000/$id/" wrangler.toml > wrangler.live.toml
wrangler() { npx wrangler "$@" --config wrangler.live.toml; }

# A database change that is live but not in this copy means that a newer version was put live by hand, from a branch
applied=$(wrangler d1 execute autopilot --remote --json --command "SELECT name FROM d1_migrations" | node -e '
  for (const r of JSON.parse(require("fs").readFileSync(0, "utf8"))[0].results) console.log(r.name);') || stop "The live database could not be read. Nothing was updated."
for name in $applied; do
  [ -f "migrations/$name" ] || stop "The live dashboard already has $name, which is not in main yet, so it is newer than main. Nothing was updated. Merge the pull request with $name and this runs again."
done

waiting=0
for file in migrations/*.sql; do
  grep -qxF "$(basename "$file")" <<< "$applied" || { echo "New database change: $(basename "$file")"; waiting=1; }
done
if [ "$waiting" = 1 ]; then
  echo "Before the change: $(date -u +%Y-%m-%dT%H:%M:%SZ). Cloudflare can take the database back to this moment for 7 days."
  wrangler d1 migrations apply autopilot --remote || stop "A database change failed, so the pages were not updated."
fi

# --keep-vars: a setting made by hand at Cloudflare stays
wrangler deploy --keep-vars 2>&1 | sed -E 's#https?://[^ ]*workers\.dev[^ ]*#(address hidden)#g' ||
  stop "Cloudflare did not take the new version, so the previous pages are still live. The reason is above."

# The sign-in page opens, and the engine's own question gets an answer from the database
works() {
  curl -fsS --max-time 20 -o /dev/null "$site/login" &&
    curl -fsS --max-time 20 -o /dev/null -H "Authorization: Bearer $ENGINE_TOKEN" "$site/api/state"
}
for _ in 1 2 3 4 5; do
  sleep "${WAIT:-10}"
  if works 2> /dev/null; then echo "The live dashboard is updated and answers."; exit 0; fi
done
wrangler rollback --yes --message "The new version did not answer" > /dev/null 2>&1 || stop "The new version does not answer, and the previous one could NOT be put back. Run npx wrangler rollback by hand."
stop "The new version did not answer, so the previous one was put back. Database changes stay."
