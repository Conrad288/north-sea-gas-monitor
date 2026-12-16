#!/usr/bin/env bash
# Commit what a data job wrote to data/public and data/history, and push it to the branch, never with --force.
#
# Usage: scripts/commit_data.sh "<commit message>" <job command...>
#   e.g. scripts/commit_data.sh "data: hourly update 2026-12-14T10:23:49Z" python -m pipeline.run --job hourly
#
# Used by .github/workflows/hourly.yml and daily.yml after their job step. Why it re-runs the job: two triggers can
# start the same workflow in the same minute (GitHub's schedule and cron-job.org, docs/architecture.md "Automation").
# The data-writer concurrency group queues the second run, but if the first one pushes while the second is waiting,
# the second rebuilds the same files from older data and its rebase conflicts (run 48763147290, 2026-12-11). Merging
# two versions of a generated file by hand is meaningless; regenerating it from the newer tip is not. So on a
# conflict: abort the rebase, reset to the remote tip, run the job again there, and commit what that run changes.
#
# Exit codes: 0 when pushed, or when there was nothing to push (no changes at all, or the re-run on the newer tip
# changed nothing: another run already wrote this data). 1 when the push failed 3 times, or when it pushed but the
# re-run of the job failed (what the re-run wrote is committed, as with the first run; the failure turns the run red).
#
# Env: GITHUB_REF_NAME (the branch; default: the current one), COMMIT_DATA_RETRY_SLEEP (seconds per attempt, 10).
# Never set -x here: the job's environment may hold an API key (daily.yml passes GIE_API_KEY for the re-run).
set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "usage: $0 \"<commit message>\" <job command...>" >&2
  exit 2
fi
message=$1
shift
job=("$@")
branch=${GITHUB_REF_NAME:-$(git rev-parse --abbrev-ref HEAD)}
retry_sleep=${COMMIT_DATA_RETRY_SLEEP:-10}
paths=(data/public data/history)
rerun_failed=false

# Stage the data folders and commit them if anything changed. Returns 1 when there is nothing to commit.
commit_if_changed() {
  git add -- "${paths[@]}"
  if git diff --cached --quiet; then
    return 1
  fi
  git status --short
  git commit -q -m "$message"
}

if ! commit_if_changed; then
  echo "No changes in data/public or data/history: nothing to commit"
  exit 0
fi

for attempt in 1 2 3; do
  if ! git fetch -q origin "$branch"; then
    echo "Attempt $attempt: could not fetch origin/$branch"
    sleep $((attempt * retry_sleep))
    continue
  fi

  if ! git rebase -q "origin/$branch"; then
    # The newer tip changed the same generated files. Start again from it and regenerate them there.
    echo "Attempt $attempt: the rebase on origin/$branch conflicted; another run pushed the same files"
    git rebase --abort
    git reset -q --hard "origin/$branch"
    echo "Re-running the job on origin/$branch ($(git rev-parse --short HEAD)): ${job[*]}"
    if ! "${job[@]}"; then
      echo "::error::The re-run of the job on the branch tip failed; whatever it wrote is committed below"
      rerun_failed=true
    fi
    if ! commit_if_changed; then
      echo "The re-run changed nothing: another run already wrote this data"
      if [ "$rerun_failed" = true ]; then
        exit 1
      fi
      exit 0
    fi
  fi

  if git push -q origin "HEAD:$branch"; then
    echo "Pushed to $branch on attempt $attempt"
    if [ "$rerun_failed" = true ]; then
      exit 1
    fi
    exit 0
  fi
  echo "Attempt $attempt: push rejected (the branch moved on)"
  sleep $((attempt * retry_sleep))
done

echo "::error::Could not push the data commit after 3 attempts (never forced)"
exit 1
