"""Repository registration, asynchronous indexing, incremental indexing, and history APIs."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from app.worker import work_once


def _git(path: Path, *args: str, when: str = "2024-02-01T00:00:00+00:00") -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@example.com",
           "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when, "GIT_CONFIG_GLOBAL": os.devnull}
    return subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, "-c", "commit.gpgsign=false", *args],
                          cwd=path, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _register(client, path: Path, **extra) -> dict:
    r = client.post("/api/repositories", json={"path": str(path), **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _index(client, repo_id: str, **body) -> dict:
    r = client.post(f"/api/repositories/{repo_id}/index", json=body or None)
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["status"] == "queued"
    assert work_once()
    status = client.get(f"/api/repositories/{repo_id}/index-status").json()
    latest = status["jobs"][0]
    assert latest["id"] == job["id"]
    return latest


def _files(client, repo_id: str, **params) -> dict[str, dict]:
    return {f["path"]: f for f in client.get(f"/api/repositories/{repo_id}/files", params=params).json()}


def test_register_validates_paths(client, allowed_root, tmp_path):
    # Outside the allowlist.
    r = client.post("/api/repositories", json={"path": str(tmp_path)})
    assert r.status_code == 403
    # Inside the allowlist but not a git repository.
    plain = allowed_root / "plain-dir"
    plain.mkdir(exist_ok=True)
    r = client.post("/api/repositories", json={"path": str(plain)})
    assert r.status_code in (400, 422)
    # Traversal out of the root.
    r = client.post("/api/repositories", json={"path": str(allowed_root / ".." / "elsewhere")})
    assert r.status_code in (400, 403, 404)
    # Unknown field rejected.
    r = client.post("/api/repositories", json={"path": str(plain), "shell": "rm -rf /"})
    assert r.status_code == 422


def test_register_list_get_and_duplicate(client, fixture_repo):
    path, _ = fixture_repo
    repo = _register(client, path, github_owner="acme", github_repo="notes")
    assert repo["default_branch"] == "main"
    assert repo["counts"]["commits"] == 0
    assert client.post("/api/repositories", json={"path": str(path)}).status_code == 409
    listed = client.get("/api/repositories").json()
    assert [r["id"] for r in listed] == [repo["id"]]
    detail = client.get(f"/api/repositories/{repo['id']}").json()
    assert detail["branches"] == ["main"]
    assert client.get("/api/repositories/00000000-0000-0000-0000-000000000000").status_code == 404
    bad = client.post("/api/repositories", json={"path": str(path), "github_owner": "../etc"})
    assert bad.status_code == 422


def test_full_index_captures_history_and_inventory(client, fixture_repo):
    path, shas = fixture_repo
    repo = _register(client, path)
    job = _index(client, repo["id"])
    assert job["status"] == "succeeded", job["error"]
    assert job["stats"]["mode"] == "full"
    assert job["stats"]["commits_new"] == 10

    files = _files(client, repo["id"])
    assert "src/authz.py" in files and "src/permissions.py" not in files
    assert "web/legacy.js" not in files
    assert files["src/authz.py"]["language"] == "python"
    assert files["web/client.ts"]["language"] == "typescript"
    assert files["svc/main.go"]["language"] == "go"
    assert files["src/authz.py"]["lineage_key"] == "src/permissions.py"
    assert all(f["content_hash"] for f in files.values() if f["path"] != "src/__init__.py")

    commits = client.get(f"/api/repositories/{repo['id']}/commits", params={"limit": 100}).json()
    assert len(commits) == 10
    merge = client.get(f"/api/repositories/{repo['id']}/commits/{shas['merge']}").json()
    assert merge["is_merge"] and len(merge["parents"]) == 2
    assert [f["path"] for f in merge["files"]] == ["src/export.py"]

    # Path history follows the rename back to the original file.
    hist = client.get(f"/api/repositories/{repo['id']}/commits", params={"path": "src/authz.py"}).json()
    assert [c["sha"] for c in hist] == [shas["rename"], shas["initial"]]

    detail = client.get(f"/api/repositories/{repo['id']}/file", params={"path": "src/authz.py"}).json()
    assert detail["path_history"] == ["src/authz.py", "src/permissions.py"]
    assert "def check_permission" in detail["content"]

    older = client.get(f"/api/repositories/{repo['id']}/file",
                       params={"path": "src/export.py", "commit": shas["export"]})
    assert older.status_code == 200, older.text
    body = older.json()
    assert body["commit_sha"] == shas["export"]
    assert "check_permission" not in body["content"]
    assert any(s["qualified_name"] == "export_notes" for s in body["symbols"])
    current = client.get(f"/api/repositories/{repo['id']}/file", params={"path": "src/export.py"}).json()
    assert "check_permission" in current["content"]
    missing = client.get(f"/api/repositories/{repo['id']}/file",
                         params={"path": "src/export.py", "commit": "deadbeef"})
    assert missing.status_code == 400


def test_secrets_are_redacted_in_api_output(client, fixture_repo, fixture_builder):
    path, _ = fixture_repo
    repo = _register(client, path)
    _index(client, repo["id"])
    content = client.get(f"/api/repositories/{repo['id']}/file",
                         params={"path": "docs/configuration.md"}).json()["content"]
    assert fixture_builder.FAKE_TOKEN not in content
    assert "REDACTED" in content


def test_incremental_index_processes_only_changes(client, fixture_repo):
    path, shas = fixture_repo
    repo = _register(client, path)
    first = _index(client, repo["id"])
    assert first["status"] == "succeeded"

    unchanged = _index(client, repo["id"])
    assert unchanged["stats"]["mode"] == "unchanged"
    assert unchanged["stats"]["commits_new"] == 0
    assert unchanged["stats"]["files_processed"] == 0

    # Rename (with edit), modification, deletion, and addition in new commits.
    _git(path, "mv", "src/cache.py", "src/note_cache.py")
    (path / "src" / "note_cache.py").write_text((path / "src" / "note_cache.py").read_text() + "\n# moved\n")
    (path / "svc" / "main.go").unlink()
    (path / "web" / "new.js").write_text("export const answer = 42;\n")
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", "Restructure cache module")
    head = _git(path, "rev-parse", "HEAD")

    inc = _index(client, repo["id"])
    assert inc["status"] == "succeeded", inc["error"]
    assert inc["stats"]["mode"] == "incremental"
    assert inc["stats"]["commits_new"] == 1
    assert inc["stats"]["files_renamed"] == 1
    assert inc["stats"]["files_deleted"] == 1
    assert inc["stats"]["files_processed"] == 2  # note_cache.py (edited) + new.js

    files = _files(client, repo["id"], include_deleted="true")
    assert files["svc/main.go"]["is_deleted"] is True
    assert "src/cache.py" not in files
    assert files["src/note_cache.py"]["lineage_key"] == "src/cache.py"
    assert files["web/new.js"]["is_deleted"] is False

    status = client.get(f"/api/repositories/{repo['id']}/index-status").json()
    assert status["snapshot_commit_sha"] == head
    assert status["index_states"][0]["last_commit_sha"] == head
    hist = client.get(f"/api/repositories/{repo['id']}/commits", params={"path": "src/note_cache.py"}).json()
    assert [c["sha"] for c in hist] == [head, shas["undocumented"], shas["cache"]]


def test_branch_selection_and_merge_of_new_branch(client, fixture_repo):
    path, _ = fixture_repo
    repo = _register(client, path)
    _index(client, repo["id"])
    _git(path, "checkout", "-q", "-b", "topic")
    (path / "src" / "topic.py").write_text("def topic():\n    return 1\n")
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", "Topic work")
    _git(path, "checkout", "-q", "main")

    job = _index(client, repo["id"], branch="topic")
    assert job["status"] == "succeeded", job["error"]
    assert job["stats"]["branch"] == "topic"
    assert job["stats"]["commits_new"] == 1
    assert "src/topic.py" in _files(client, repo["id"])

    # Switching back to main removes the topic-only file from the snapshot.
    back = _index(client, repo["id"], branch="main")
    assert back["stats"]["mode"] == "incremental"
    assert "src/topic.py" not in _files(client, repo["id"])

    assert client.post(f"/api/repositories/{repo['id']}/index", json={"branch": "--evil"}).status_code == 400
    bad = _index(client, repo["id"], branch="nope")
    assert bad["status"] == "failed"
    assert "Unknown ref" in bad["error"]


def test_exclusions_size_limits_symlinks_and_binaries(client, fixture_repo, settings, monkeypatch):
    path, _ = fixture_repo
    (path / "node_modules" / "pkg").mkdir(parents=True)
    (path / "node_modules" / "pkg" / "index.js").write_text("module.exports = 1;\n")
    (path / "big.txt").write_text("x" * 5000)
    (path / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00binary")
    (path / "generated").mkdir()
    (path / "generated" / "out.py").write_text("X = 1\n")
    _git(path, "add", "-A")
    # A symlink committed as a tree entry (mode 120000), without needing OS symlink support.
    blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=path, input=b"../../etc/passwd",
                          capture_output=True, check=True).stdout.decode().strip()
    _git(path, "update-index", "--add", "--cacheinfo", f"120000,{blob},evil-link")
    _git(path, "commit", "-q", "-m", "Add assorted files")

    monkeypatch.setattr(settings, "max_file_bytes", 4096)
    repo = _register(client, path, exclude_patterns=["generated/**"])
    job = _index(client, repo["id"])
    assert job["status"] == "succeeded", job["error"]
    files = _files(client, repo["id"])
    assert files["node_modules/pkg/index.js"]["parse_status"] == "excluded"
    assert files["generated/out.py"]["parse_status"] == "excluded"
    assert files["big.txt"]["parse_status"] == "too_large"
    assert files["image.png"]["parse_status"] == "binary"
    assert files["evil-link"]["parse_status"] == "skipped_symlink"
    assert files["evil-link"]["content_hash"] is None


def test_repository_limits_fail_job(client, fixture_repo, settings, monkeypatch):
    path, _ = fixture_repo
    monkeypatch.setattr(settings, "max_repo_files", 3)
    repo = _register(client, path)
    job = _index(client, repo["id"])
    assert job["status"] == "failed"
    assert "MAX_REPO_FILES" in job["error"]
    failed = client.get("/api/jobs", params={"status": "failed"}).json()
    assert [j["id"] for j in failed] == [job["id"]]


def test_only_one_active_index_job(client, fixture_repo):
    path, _ = fixture_repo
    repo = _register(client, path)
    assert client.post(f"/api/repositories/{repo['id']}/index").status_code == 202
    assert client.post(f"/api/repositories/{repo['id']}/index").status_code == 409
    assert work_once()
    assert not work_once()


def test_content_deduplication_and_deletion(client, fixture_repo, allowed_root, fixture_builder, database_url):
    from sqlalchemy import create_engine, text

    path, _ = fixture_repo
    copy = allowed_root / (path.name + "-copy")
    fixture_builder.build(copy)
    a = _register(client, path)
    b = _register(client, copy)
    _index(client, a["id"])
    engine = create_engine(database_url)
    with engine.connect() as c:
        after_a = c.execute(text("SELECT count(*) FROM file_contents")).scalar()
    _index(client, b["id"])
    with engine.connect() as c:
        after_b = c.execute(text("SELECT count(*) FROM file_contents")).scalar()
    assert after_a == after_b  # identical content is stored once

    assert client.delete(f"/api/repositories/{a['id']}").status_code == 204
    assert client.get(f"/api/repositories/{a['id']}").status_code == 404
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM commits WHERE repository_id = :r"), {"r": a["id"]}).scalar() == 0
        assert c.execute(text("SELECT count(*) FROM file_contents")).scalar() == after_b  # still used by b
    assert client.delete(f"/api/repositories/{b['id']}").status_code == 204
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM file_contents")).scalar() == 0
    engine.dispose()


@pytest.mark.parametrize("bad", ["../etc/passwd", "/abs/path", "a/../../b", "C:\\windows", "a\x00b"])
def test_file_endpoint_rejects_unsafe_paths(client, fixture_repo, bad):
    path, _ = fixture_repo
    repo = _register(client, path)
    r = client.get(f"/api/repositories/{repo['id']}/file", params={"path": bad})
    assert r.status_code in (400, 422)
