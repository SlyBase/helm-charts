#!/usr/bin/env python3
"""Self-check for release-please-automerge-gate.sh (stdlib only, no framework).

Run: python3 .github/scripts/test_automerge_gate.py

The gate script decides whether a release-please PR is safe to auto-merge.
It is invoked by release-please-automerge.yml twice per run: once for the
initial decision and once right before the merge, so a force-push of the PR
head (e.g. the artifacthub annotation sync landing late) cannot make the
merge pin a stale commit.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

_SCRIPT = Path(__file__).with_name("release-please-automerge-gate.sh")

BASE_ENV = {
    "PR": "1",
    "PR_STATE": "OPEN",
    "PR_CROSS": "false",
    "PR_HEAD_REF": "release-please--branches--main--components--wordpress",
    "GITHUB_REPOSITORY": "test/repo",
    "CI_REPO_ROOT": "/tmp",
    "CI_MANIFEST": "{}",
    "CI_HEAD_MANIFEST": "{}",
    "CI_HEAD_SHA": "abc123def456",
    "CI_SYNC_SCRIPT": "true",
}


def env_for(**over) -> dict[str, str]:
    e = dict(BASE_ENV)
    e.update({k: str(v) for k, v in over.items() if v is not None})
    return e


def run_gate(env: dict[str, str]) -> subprocess.CompletedProcess:
    """Run the gate script with the given environment."""
    base = dict(os.environ)
    base.update(env)
    out = base.get("GITHUB_OUTPUT")
    if out:
        Path(out).touch()
    return subprocess.run(
        ["bash", str(_SCRIPT)],
        capture_output=True,
        text=True,
        env=base,
        timeout=15,
    )


def make_repo(tmp: str, chart_version: str) -> tuple[Path, str]:
    """Create a minimal chart repo; returns (repo_path, head_sha)."""
    repo = Path(tmp) / "repo"
    (repo / "charts" / "wordpress").mkdir(parents=True)
    (repo / "charts" / "wordpress" / "Chart.yaml").write_text(
        f"name: wordpress\nversion: {chart_version}\n"
    )
    (repo / "charts" / "wordpress" / "CHANGELOG.md").write_text("# Changelog\n")
    # The gate's sync check uses git checkout/diff — give the tests a real repo.
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
        cwd=repo, check=True,
    )
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()
    return repo, sha


def test_pr_not_open_skips():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        r = run_gate(env_for(GITHUB_OUTPUT=str(out), PR_STATE="MERGED"))
        assert "merge=false" in out.read_text(), r.stdout
        assert "is MERGED" in r.stdout


def test_cross_repo_skips():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        r = run_gate(env_for(GITHUB_OUTPUT=str(out), PR_CROSS="true"))
        assert "merge=false" in out.read_text(), r.stdout
        assert "cross-repository PR" in r.stdout


def test_not_release_branch_skips():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        r = run_gate(env_for(GITHUB_OUTPUT=str(out), PR_HEAD_REF="feature/my-branch"))
        assert "merge=false" in out.read_text(), r.stdout
        assert "not a release-please branch" in r.stdout


def test_missing_chart_skips():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        repo = Path(tmp) / "repo"
        repo.mkdir()
        r = run_gate(env_for(GITHUB_OUTPUT=str(out), CI_REPO_ROOT=str(repo)))
        assert "merge=false" in out.read_text(), r.stdout
        assert "no chart at charts/" in r.stdout


def test_version_unchanged_skips():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        repo, sha = make_repo(tmp, "5.8.12")
        r = run_gate(
            env_for(
                GITHUB_OUTPUT=str(out),
                CI_REPO_ROOT=str(repo),
                CI_MANIFEST='{"charts/wordpress": "5.8.12"}',
                CI_HEAD_MANIFEST='{"charts/wordpress": "5.8.12"}',
                CI_HEAD_SHA=sha,
            )
        )
        assert "merge=false" in out.read_text(), r.stdout
        assert "no version change" in r.stdout


def test_missing_version_skips():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        repo, sha = make_repo(tmp, "5.8.13")
        r = run_gate(
            env_for(
                GITHUB_OUTPUT=str(out),
                CI_REPO_ROOT=str(repo),
                CI_MANIFEST='{"charts/other": "1.0.0"}',
                CI_HEAD_MANIFEST='{"charts/other": "1.1.0"}',
                CI_HEAD_SHA=sha,
            )
        )
        assert "merge=false" in out.read_text(), r.stdout
        assert "could not read versions" in r.stdout


def test_prerelease_skips():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        repo, sha = make_repo(tmp, "5.8.13-rc1")
        r = run_gate(
            env_for(
                GITHUB_OUTPUT=str(out),
                CI_REPO_ROOT=str(repo),
                CI_MANIFEST='{"charts/wordpress": "5.8.12"}',
                CI_HEAD_MANIFEST='{"charts/wordpress": "5.8.13-rc1"}',
                CI_HEAD_SHA=sha,
            )
        )
        assert "merge=false" in out.read_text(), r.stdout
        assert "prerelease" in r.stdout


def test_major_bump_skips():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        repo, sha = make_repo(tmp, "6.0.0")
        marker = Path(tmp) / "assigned.marker"
        r = run_gate(
            env_for(
                GITHUB_OUTPUT=str(out),
                CI_REPO_ROOT=str(repo),
                CI_MANIFEST='{"charts/wordpress": "5.8.12"}',
                CI_HEAD_MANIFEST='{"charts/wordpress": "6.0.0"}',
                CI_HEAD_SHA=sha,
                ON_MANUAL_REVIEW_CMD=f"touch {marker}",
            )
        )
        assert "merge=false" in out.read_text(), r.stdout
        assert "major bump" in r.stdout
        assert marker.exists(), "ON_MANUAL_REVIEW_CMD did not run on major bump"


def test_prerelease_runs_manual_review_hook():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        repo, sha = make_repo(tmp, "5.8.13-rc1")
        marker = Path(tmp) / "assigned.marker"
        r = run_gate(
            env_for(
                GITHUB_OUTPUT=str(out),
                CI_REPO_ROOT=str(repo),
                CI_MANIFEST='{"charts/wordpress": "5.8.12"}',
                CI_HEAD_MANIFEST='{"charts/wordpress": "5.8.13-rc1"}',
                CI_HEAD_SHA=sha,
                ON_MANUAL_REVIEW_CMD=f"touch {marker}",
            )
        )
        assert "merge=false" in out.read_text(), r.stdout
        assert marker.exists(), "ON_MANUAL_REVIEW_CMD did not run on prerelease"


def test_patch_bump_proceeds():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        repo, sha = make_repo(tmp, "5.8.13")
        r = run_gate(
            env_for(
                GITHUB_OUTPUT=str(out),
                CI_REPO_ROOT=str(repo),
                CI_MANIFEST='{"charts/wordpress": "5.8.12"}',
                CI_HEAD_MANIFEST='{"charts/wordpress": "5.8.13"}',
                CI_HEAD_SHA=sha,
            )
        )
        text = out.read_text()
        assert "merge=true" in text, f"gate output: {text}, stdout: {r.stdout}"
        assert "chart=wordpress" in text
        assert "version=5.8.13" in text
        assert f"head_sha={sha}" in text
        assert "decision: MERGE" in r.stdout


def test_minor_bump_proceeds():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        repo, sha = make_repo(tmp, "5.9.0")
        r = run_gate(
            env_for(
                GITHUB_OUTPUT=str(out),
                CI_REPO_ROOT=str(repo),
                CI_MANIFEST='{"charts/wordpress": "5.8.12"}',
                CI_HEAD_MANIFEST='{"charts/wordpress": "5.9.0"}',
                CI_HEAD_SHA=sha,
            )
        )
        assert "merge=true" in out.read_text(), r.stdout


def test_annotation_not_synced_skips():
    """Sync script produces a Chart.yaml diff => not synced yet => skip."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        repo, sha = make_repo(tmp, "5.8.13")
        sync = Path(tmp) / "sync.sh"
        sync.write_text('#!/bin/bash\necho "  artifacthub.io/changes: pending" >> charts/wordpress/Chart.yaml\n')
        sync.chmod(0o755)
        r = run_gate(
            env_for(
                GITHUB_OUTPUT=str(out),
                CI_REPO_ROOT=str(repo),
                CI_MANIFEST='{"charts/wordpress": "5.8.12"}',
                CI_HEAD_MANIFEST='{"charts/wordpress": "5.8.13"}',
                CI_HEAD_SHA=sha,
                CI_SYNC_SCRIPT=str(sync),
            )
        )
        assert "merge=false" in out.read_text(), r.stdout
        assert "not synced yet" in r.stdout


def test_recheck_fresh_head_is_used():
    """A fresh CI_HEAD_SHA pins the merge to the NEW head.

    Regression test for the 2026-12-22 incident: release-please force-pushed
    the annotation sync while checks were pending; the workflow merged with
    the stale gate head_sha and GitHub refused the merge ("Head branch was
    modified"). The re-check run before merging must pass the current head.
    """
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "gate.out"
        repo, sha = make_repo(tmp, "5.8.13")
        env = env_for(
            GITHUB_OUTPUT=str(out),
            CI_REPO_ROOT=str(repo),
            CI_MANIFEST='{"charts/wordpress": "5.8.12"}',
            CI_HEAD_MANIFEST='{"charts/wordpress": "5.8.13"}',
            CI_HEAD_SHA=sha,
        )
        r = run_gate(env)
        assert f"head_sha={sha}" in out.read_text(), r.stdout


if __name__ == "__main__":
    import sys

    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = []
    for t in tests:
        try:
            t()
            print(f"PASS {t.__name__}")
        except Exception as e:
            print(f"FAIL {t.__name__}: {type(e).__name__}: {e}")
            failed.append(t.__name__)

    if failed:
        print(f"\n{len(failed)} of {len(tests)} tests failed.")
        sys.exit(1)
    print(f"\nAll {len(tests)} tests passed.")