#!/usr/bin/env bash
# Build the web app against the deployed API and publish it to Cloudflare Pages (project: student-mindmap).
# Needs a one-time login by you:  npx -y wrangler@3 login      (Wrangler 3 because the newest needs Node >= 22.19)
set -euo pipefail
cd "$(dirname "$0")/../.."
API_BASE=$(grep '^API_BASE=' infra/aws/outputs.env | cut -d= -f2)
PROJECT=${PAGES_PROJECT:-student-mindmap}
W="npx -y wrangler@3"
if ! $W whoami 2>&1 | grep -q "associated with the email"; then echo "Not logged in to Cloudflare. Run: npx -y wrangler@3 login" >&2; exit 1; fi
echo "building web app for API $API_BASE"
(cd web && npm install --silent && VITE_API_BASE="$API_BASE" npm run build 2>&1 | tail -3)
$W pages project list 2>/dev/null | grep -q "$PROJECT" || $W pages project create "$PROJECT" --production-branch main
$W pages deploy web/dist --project-name "$PROJECT" --branch main --commit-dirty=true 2>&1 | tail -6
