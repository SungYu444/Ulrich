"""Git history parsing against the deterministic fixture repository (no database needed)."""

from __future__ import annotations

import pytest

from app.gitops.history import GitRepository
from app.gitops.runner import GitError, GitRunner, validate_ref


@pytest.fixture()
def git(fixture_repo):
    path, _ = fixture_repo
    return GitRepository(GitRunner(path, timeout=30))


def test_log_includes_all_commits_with_merge_parents(git, fixture_repo):
    _, shas = fixture_repo
    commits = git.log(git.resolve("main"))
    by_sha = {c.sha: c for c in commits}
    assert set(shas.values()) == set(by_sha)
    merge = by_sha[shas["merge"]]
    assert merge.is_merge
    assert merge.parents == [shas["config"], shas["export"]]
    # Merge changes are computed against the first parent: the merged-in export file.
    assert [(c.change_type, c.path) for c in merge.changes] == [("A", "src/export.py")]
    # Side-branch commit is present even though it is not on the first-parent chain.
    assert by_sha[shas["export"]].parents == [shas["cache"]]


def test_rename_and_delete_are_detected(git, fixture_repo):
    _, shas = fixture_repo
    by_sha = {c.sha: c for c in git.log(git.resolve("main"))}
    rename = {c.path: c for c in by_sha[shas["rename"]].changes}
    assert rename["src/authz.py"].change_type == "R"
    assert rename["src/authz.py"].old_path == "src/permissions.py"
    assert rename["src/authz.py"].similarity == 100
    assert rename["src/app.py"].change_type == "M"
    assert rename["src/app.py"].additions == 1 and rename["src/app.py"].deletions == 1
    deleted = by_sha[shas["delete"]].changes
    assert [(c.change_type, c.path) for c in deleted] == [("D", "web/legacy.js")]


def test_commit_metadata(git, fixture_repo):
    _, shas = fixture_repo
    c = {c.sha: c for c in git.log(git.resolve("main"))}[shas["security"]]
    assert c.author_name == "Alice Example"
    assert c.authored_at.isoformat() == "2024-01-15T14:00:00+00:00"
    assert c.summary == "Fix authorization bypass in streaming export (#12)"
    assert "manual check_permission" in c.message
    assert {ch.path for ch in c.changes} == {"src/export.py", "docs/adr/0002-manual-permission-check-for-export.md"}


def test_incremental_log_excludes_known_heads(git, fixture_repo):
    _, shas = fixture_repo
    newer = git.log(git.resolve("main"), exclude=[shas["rename"]])
    assert [c.sha for c in newer] == [shas["security"], shas["undocumented"], shas["delete"], shas["injection"]]


def test_diff_tree_between_snapshots(git, fixture_repo):
    _, shas = fixture_repo
    changes = {c.path: c for c in git.diff_tree(shas["merge"], shas["injection"])}
    assert changes["src/authz.py"].change_type == "R"
    assert changes["web/legacy.js"].change_type == "D"
    assert changes["src/cache.py"].change_type == "M"


def test_ls_tree_and_blobs(git, fixture_repo):
    _, shas = fixture_repo
    tree = {e.path: e for e in git.ls_tree(shas["injection"])}
    assert "src/authz.py" in tree and "web/legacy.js" not in tree
    blobs = git.read_blobs([tree["src/cache.py"].sha], max_total=10_000)
    assert b"CACHE_TTL_SECONDS = 37" in blobs[tree["src/cache.py"].sha]


def test_line_history_and_blame(git, fixture_repo):
    _, shas = fixture_repo
    head = shas["injection"]
    assert shas["security"] in git.line_history(head, "src/export.py", 6, 9)
    blame = git.blame_commits(head, "src/cache.py", 5, 5)
    assert list(blame) == [shas["undocumented"]]


@pytest.mark.parametrize("ref", ["--upload-pack=evil", "-x", "a..b", "main;rm -rf /", "a b", "", "x" * 300])
def test_unsafe_refs_rejected(ref):
    with pytest.raises(GitError):
        validate_ref(ref)


def test_hooks_are_not_executed(git, fixture_repo, tmp_path):
    path, _ = fixture_repo
    marker = tmp_path / "hook-ran"
    hooks = path / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    for name in ("post-checkout", "pre-commit", "post-index-change", "reference-transaction"):
        (hooks / name).write_text(f"#!/bin/sh\necho ran > '{marker.as_posix()}'\n")
    git.log(git.resolve("main"))
    git.ls_tree(git.resolve("main"))
    assert not marker.exists()


def test_unknown_ref(git):
    with pytest.raises(GitError):
        git.resolve("does-not-exist")
