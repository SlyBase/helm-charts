#!/usr/bin/env bash
# release-please-automerge-gate.sh — decide whether a release PR is safe to merge.
#
# Called by release-please-automerge.yml twice per run: once for the initial
# decision and once right before the merge (re-check). Release-please
# force-pushes the artifacthub annotation sync shortly after opening the PR;
# if that lands while checks are pending, the merge must pin the NEW head —
# re-running this gate right before the merge guarantees that.
#
# Env (all required):
#   PR               release PR number (for logging)
#   PR_STATE         state of the PR (OPEN/CLOSED/MERGED)
#   PR_CROSS         "true" if the PR is cross-repository
#   PR_HEAD_REF      head branch name
#   CI_REPO_ROOT     repository root (checkout of the base branch)
#   CI_MANIFEST      content of .release-please-manifest.json on the base
#   CI_HEAD_MANIFEST content of .release-please-manifest.json on the PR head
#   CI_HEAD_SHA      commit SHA of the PR head (must exist in CI_REPO_ROOT)
#   CI_SYNC_SCRIPT   command prefix of the artifacthub sync script
#
# Env (optional):
#   GATE_OUTPUT_FILE     file to write merge=/chart=/version=/head_sha= to
#                        (defaults to $GITHUB_OUTPUT, then /dev/stdout)
#   ON_MANUAL_REVIEW_CMD command to run when the bump stays manual
#                        (major/prerelease); word-split, failures tolerated
#
# Exit: 0 once a decision was reached (merge=true or merge=false in the
# output file); non-zero only on unexpected errors.
set -euo pipefail

OUT="${GATE_OUTPUT_FILE:-${GITHUB_OUTPUT:-/dev/stdout}}"
skip() {
  echo "decision: SKIP — $1"
  echo "merge=false" >>"$OUT"
  exit 0
}

# Optional: command run when the bump stays manual (major/prerelease) so the
# workflow can notify (e.g. assign a human) without the script needing gh.
on_manual_review() {
  if [ -n "${ON_MANUAL_REVIEW_CMD:-}" ]; then $ON_MANUAL_REVIEW_CMD || true; fi
}

# --- Inputs from environment ---
: "${PR:?PR must be set}"
: "${PR_STATE:?PR_STATE must be set}"
: "${PR_CROSS:?PR_CROSS must be set}"
: "${PR_HEAD_REF:?PR_HEAD_REF must be set}"

[ "$PR_STATE" = "OPEN" ] || skip "PR #$PR is $PR_STATE"
[ "$PR_CROSS" != "true" ] || skip "cross-repository PR"

case "$PR_HEAD_REF" in
  release-please--branches--main--components--*) ;;
  *) skip "not a release-please branch ($PR_HEAD_REF)" ;;
esac

# Only needed from here on — a gone head branch may leave the head vars empty,
# and the checks above then already skipped before they are touched.
: "${CI_REPO_ROOT:?CI_REPO_ROOT must be set}"
: "${CI_MANIFEST:?CI_MANIFEST must be set}"
: "${CI_HEAD_MANIFEST:?CI_HEAD_MANIFEST must be set}"
: "${CI_HEAD_SHA:?CI_HEAD_SHA must be set}"
: "${CI_SYNC_SCRIPT:?CI_SYNC_SCRIPT must be set}"

chart="${PR_HEAD_REF##*--components--}"
cd "$CI_REPO_ROOT"
[ -f "charts/$chart/Chart.yaml" ] || skip "no chart at charts/$chart"

old=$(echo "$CI_MANIFEST" | jq -r --arg c "charts/$chart" '.[$c] // empty')
new=$(echo "$CI_HEAD_MANIFEST" | jq -r --arg c "charts/$chart" '.[$c] // empty')
echo "chart=$chart  old=$old  new=$new"

{ [ -n "$old" ] && [ -n "$new" ]; } || skip "could not read versions"
[ "$old" != "$new" ] || skip "no version change"
case "$new" in *-*) on_manual_review; skip "prerelease $new" ;; esac

# Patch + Minor auto-merge; a MAJOR bump stays manual.
if [ "${new%%.*}" != "${old%%.*}" ]; then
  on_manual_review
  skip "major bump $old -> $new (manual review)"
fi

# The artifacthub.io/changes annotation is derived from CHANGELOG.md by
# release-please.yml right after the PR is opened. Re-run that (idempotent)
# script against the head's files: no diff => already synced => safe to merge.
# A diff means the sync push hasn't landed yet; bail and let the resulting
# 'synchronize' event (or the next retrigger) re-run the workflow.
git checkout --quiet "$CI_HEAD_SHA" -- "charts/$chart/Chart.yaml" "charts/$chart/CHANGELOG.md"
$CI_SYNC_SCRIPT --chart-dir "charts/$chart"
git diff --quiet -- "charts/$chart/Chart.yaml" \
  || skip "artifacthub.io/changes not synced yet"

echo "decision: MERGE — $chart $old -> $new (head $CI_HEAD_SHA)"
{
  echo "merge=true"
  echo "chart=$chart"
  echo "version=$new"
  echo "head_sha=$CI_HEAD_SHA"
} >>"$OUT"