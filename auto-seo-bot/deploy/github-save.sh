#!/usr/bin/env bash
# Used by the GitHub Actions workflows: refresh DASHBOARD.md and save the bot's history
# (data/seo_bot.db) back into the repository, so the next run remembers everything.
#
# If the branch changed during the run (e.g. someone merged a pull request), take the
# latest branch and put this run's history and dashboard on top of it. Bot runs never
# overlap (they share a concurrency group), so this run's history is the newest one.
set -euo pipefail
python -m app.cli dashboard --output DASHBOARD.md --actions-url "${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/actions"
git config user.name "seo-bot"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

branch="${GITHUB_REF_NAME:-$(git branch --show-current)}"
message="${1:-SEO bot update} ($(date -u '+%Y-%m-%d %H:%M') UTC)"
keep="$(mktemp -d)"

commit_results() {
  git add -f data/seo_bot.db DASHBOARD.md
  if git diff --cached --quiet; then
    return 1
  fi
  git commit -q -m "$message"
}

if ! commit_results; then
  echo "Nothing to save."
  exit 0
fi

for attempt in 1 2 3 4; do
  if git push -q origin "HEAD:${branch}"; then
    echo "Saved."
    exit 0
  fi
  echo "The branch changed during the run (attempt $attempt); saving on top of the latest version…"
  sleep $((attempt * 5))
  cp data/seo_bot.db DASHBOARD.md "$keep/"
  git fetch -q origin "$branch"
  git reset -q --hard "origin/${branch}"
  mkdir -p data
  cp "$keep/seo_bot.db" data/seo_bot.db
  cp "$keep/DASHBOARD.md" DASHBOARD.md
  commit_results || { echo "Nothing left to save."; exit 0; }
done
echo "Could not save results." >&2
exit 1
