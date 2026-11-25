#!/usr/bin/env bash
# Used by the GitHub Actions workflows: refresh DASHBOARD.md and save the bot's history
# (data/seo_bot.db) back into the repository, so the next run remembers everything.
set -euo pipefail
python -m app.cli dashboard --output DASHBOARD.md --actions-url "${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/actions"
git config user.name "seo-bot"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add -f data/seo_bot.db DASHBOARD.md
if git diff --cached --quiet; then
  echo "Nothing to save."
  exit 0
fi
git commit -q -m "${1:-SEO bot update} ($(date -u '+%Y-%m-%d %H:%M') UTC)"
branch="${GITHUB_REF_NAME:-$(git branch --show-current)}"
for attempt in 1 2 3; do
  if git push -q origin "HEAD:${branch}"; then
    echo "Saved."
    exit 0
  fi
  echo "Push failed (attempt $attempt), retrying…"
  sleep $((attempt * 5))
  git pull -q --rebase origin "$branch"
done
echo "Could not save results." >&2
exit 1
