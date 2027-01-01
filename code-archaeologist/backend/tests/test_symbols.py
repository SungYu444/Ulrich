"""Symbol indexing, stable identity across renames, symbol history, and related files (integration)."""

from __future__ import annotations

from tests.test_ingestion import _git, _index, _register


def _symbols(client, repo_id: str, **params) -> list[dict]:
    r = client.get(f"/api/repositories/{repo_id}/symbols", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _one(client, repo_id: str, name: str, path: str | None = None) -> dict:
    params = {"q": name}
    if path:
        params["path"] = path
    found = _symbols(client, repo_id, **params)
    assert len(found) == 1, found
    return found[0]


def test_java_rust_csharp_symbols_and_related_files(client, allowed_root, unique_name):
    path = allowed_root / f"langs-{unique_name}"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    files = {
        "src/main/java/com/example/notes/Authz.java": '''package com.example.notes;
import com.example.notes.auth.Checker;

/** Permission checks. */
public class Authz {
    public boolean checkPermission() { return true; }
}
''',
        "src/main/java/com/example/notes/auth/Checker.java": '''package com.example.notes.auth;
public interface Checker { boolean check(); }
''',
        "src/lib.rs": '''mod authz;
use crate::authz::Authz;
pub fn boot() { let _ = Authz { n: 1 }; }
''',
        "src/authz.rs": '''/// Permission checks.
pub struct Authz { pub n: i32 }
impl Authz {
    pub fn get(&self) -> i32 { self.n }
}
''',
        "Example/Notes/Authz.cs": '''namespace Example.Notes;
/// <summary>Permission checks.</summary>
public class Authz {
    public bool CheckPermission() { return true; }
}
''',
        "Program.cs": '''using Example.Notes;
public class Program {
    public static void Main() { var a = new Authz(); }
}
''',
    }
    for rel, content in files.items():
        dest = path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", "Add Java, Rust, and C# sources")

    repo = _register(client, path)
    assert _index(client, repo["id"])["status"] == "succeeded"
    inventory = {f["path"]: f for f in client.get(f"/api/repositories/{repo['id']}/files").json()}
    assert inventory["src/main/java/com/example/notes/Authz.java"]["language"] == "java"
    assert inventory["src/authz.rs"]["language"] == "rust"
    assert inventory["Example/Notes/Authz.cs"]["language"] == "csharp"
    assert inventory["src/main/java/com/example/notes/Authz.java"]["parse_status"] == "parsed"
    assert inventory["src/authz.rs"]["parse_status"] == "parsed"
    assert inventory["Example/Notes/Authz.cs"]["parse_status"] == "parsed"

    assert _one(client, repo["id"], "checkPermission")["kind"] == "method"
    assert _one(client, repo["id"], "Authz.get")["kind"] == "method"
    assert _one(client, repo["id"], "CheckPermission")["path"] == "Example/Notes/Authz.cs"
    boot = _one(client, repo["id"], "boot")
    assert boot["path"] == "src/lib.rs" and boot["kind"] == "function"

    java_rel = client.get(f"/api/repositories/{repo['id']}/related-files",
                          params={"path": "src/main/java/com/example/notes/Authz.java"}).json()
    assert "src/main/java/com/example/notes/auth/Checker.java" in {i["path"] for i in java_rel["imports"]}
    rust_rel = client.get(f"/api/repositories/{repo['id']}/related-files",
                          params={"path": "src/lib.rs"}).json()
    assert "src/authz.rs" in {i["path"] for i in rust_rel["imports"]}
    cs_rel = client.get(f"/api/repositories/{repo['id']}/related-files",
                        params={"path": "Program.cs"}).json()
    assert "Example/Notes" in {i["path"] for i in cs_rel["imports"]}


def test_kotlin_ruby_c_cpp_symbols_and_related_files(client, allowed_root, unique_name):
    path = allowed_root / f"langs2-{unique_name}"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    files = {
        "src/main/kotlin/com/example/notes/Authz.kt": '''package com.example.notes
import com.example.notes.auth.Checker

/** Permission checks. */
class Authz {
    fun checkPermission(): Boolean {
        return true
    }
}
''',
        "src/main/kotlin/com/example/notes/auth/Checker.kt": '''package com.example.notes.auth
interface Checker {
    fun check(): Boolean
}
''',
        "lib/notes/authz.rb": '''# Permission checks.
class Authz
  def check_permission
    true
  end
end
''',
        "app/client.rb": '''require_relative "../lib/notes/authz"
''',
        "include/authz.h": '''int check_permission(const char *user);
''',
        "src/authz.c": '''#include "authz.h"
int check_permission(const char *user) { return 1; }
''',
        "src/authz.cpp": '''#include "authz.hpp"
class Authz { public: bool checkPermission(); };
''',
        "src/authz.hpp": '''class Authz;
''',
    }
    for rel, content in files.items():
        dest = path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", "Add Kotlin, Ruby, C, and C++ sources")

    repo = _register(client, path)
    assert _index(client, repo["id"])["status"] == "succeeded"
    inventory = {f["path"]: f for f in client.get(f"/api/repositories/{repo['id']}/files").json()}
    assert inventory["src/main/kotlin/com/example/notes/Authz.kt"]["parse_status"] == "parsed"
    assert inventory["lib/notes/authz.rb"]["parse_status"] == "parsed"
    assert inventory["src/authz.c"]["parse_status"] == "parsed"
    assert inventory["src/authz.cpp"]["parse_status"] == "parsed"

    assert _one(client, repo["id"], "checkPermission", "src/main/kotlin/com/example/notes/Authz.kt")["kind"] == "method"
    assert _one(client, repo["id"], "check_permission", "lib/notes/authz.rb")["kind"] == "method"
    assert _one(client, repo["id"], "check_permission", "src/authz.c")["kind"] == "function"
    assert _one(client, repo["id"], "Authz", "src/authz.cpp")["kind"] == "class"

    kt_rel = client.get(f"/api/repositories/{repo['id']}/related-files",
                        params={"path": "src/main/kotlin/com/example/notes/Authz.kt"}).json()
    assert "src/main/kotlin/com/example/notes/auth/Checker.kt" in {i["path"] for i in kt_rel["imports"]}
    rb_rel = client.get(f"/api/repositories/{repo['id']}/related-files",
                        params={"path": "app/client.rb"}).json()
    assert "lib/notes/authz.rb" in {i["path"] for i in rb_rel["imports"]}
    c_rel = client.get(f"/api/repositories/{repo['id']}/related-files",
                       params={"path": "src/authz.c"}).json()
    assert "include/authz.h" in {i["path"] for i in c_rel["imports"]}


def test_symbols_extracted_for_all_languages(client, fixture_repo):
    path, _ = fixture_repo
    repo = _register(client, path)
    assert _index(client, repo["id"])["status"] == "succeeded"

    files = {f["path"]: f for f in client.get(f"/api/repositories/{repo['id']}/files").json()}
    assert files["src/authz.py"]["parse_status"] == "parsed"
    assert files["svc/main.go"]["parse_status"] == "parsed"
    assert files["README.md"]["parse_status"] != "parsed"

    check = _one(client, repo["id"], "check_permission")
    assert check["path"] == "src/authz.py" and check["kind"] == "function"
    export = _one(client, repo["id"], "export_notes")
    assert export["path"] == "src/export.py"
    assert _one(client, repo["id"], "NoteCache.get")["kind"] == "method"
    assert _one(client, repo["id"], "NoteClient")["path"] == "web/client.ts"
    assert any(s["path"] == "svc/main.go" for s in _symbols(client, repo["id"], path="svc/main.go"))
    assert _symbols(client, repo["id"], path="web/legacy.js") == []  # deleted file has no symbols

    # Innermost-first lookup by line.
    at = _symbols(client, repo["id"], path="src/export.py", line=export["start_line"] + 6)
    assert at[0]["qualified_name"] == "export_notes.stream"
    assert at[-1]["qualified_name"] == "export_notes"

    detail = client.get(f"/api/repositories/{repo['id']}/symbols/{export['id']}").json()
    assert "check_permission" in detail["source"]
    assert [c["qualified_name"] for c in detail["children"]] == ["export_notes.stream"]
    assert client.get(f"/api/repositories/{repo['id']}/symbols/999999").status_code == 404
    assert client.get(f"/api/repositories/{repo['id']}/symbols", params={"path": "../etc"}).status_code == 400


def test_stable_key_survives_rename(client, fixture_repo, fixture_builder):
    path, shas = fixture_repo
    repo = _register(client, path)
    # Index only up to before the rename, then incrementally to HEAD.
    _git(path, "branch", "pre-rename", shas["merge"])
    assert _index(client, repo["id"], branch="pre-rename")["status"] == "succeeded"
    before = _one(client, repo["id"], "check_permission")
    assert before["path"] == "src/permissions.py"
    assert _index(client, repo["id"], branch="main")["status"] == "succeeded"
    after = _one(client, repo["id"], "check_permission")
    assert after["path"] == "src/authz.py"
    assert after["stable_key"] == before["stable_key"]
    # A full re-index produces the same identity.
    assert _index(client, repo["id"], full=True)["status"] == "succeeded"
    assert _one(client, repo["id"], "check_permission")["stable_key"] == before["stable_key"]


def test_symbol_history_and_line_history(client, fixture_repo):
    path, shas = fixture_repo
    repo = _register(client, path)
    _index(client, repo["id"])
    export = _one(client, repo["id"], "export_notes")
    h = client.get(f"/api/repositories/{repo['id']}/symbols/{export['id']}/history").json()
    by_sha = {c["sha"]: c for c in h["commits"]}
    assert "modified_lines" in by_sha[shas["security"]]["reasons"]
    assert "last_touched_lines" in by_sha[shas["security"]]["reasons"]
    assert h["introduced_by"] == shas["export"]
    assert h["warnings"] == []

    ttl = _one(client, repo["id"], "CACHE_TTL_SECONDS")
    h = client.get(f"/api/repositories/{repo['id']}/symbols/{ttl['id']}/history").json()
    blamed = [c["sha"] for c in h["commits"] if "last_touched_lines" in c["reasons"]]
    assert blamed == [shas["undocumented"]]

    # check_permission history follows the rename back to the initial commit.
    check = _one(client, repo["id"], "check_permission")
    h = client.get(f"/api/repositories/{repo['id']}/symbols/{check['id']}/history").json()
    assert h["path_history"] == ["src/authz.py", "src/permissions.py"]
    assert h["introduced_by"] == shas["initial"]

    r = client.get(f"/api/repositories/{repo['id']}/history",
                   params={"path": "src/cache.py", "start_line": 3, "end_line": 3})
    assert r.status_code == 200
    assert client.get(f"/api/repositories/{repo['id']}/history",
                      params={"path": "src/cache.py", "start_line": 5, "end_line": 3}).status_code == 400
    assert client.get(f"/api/repositories/{repo['id']}/history",
                      params={"path": "web/legacy.js", "start_line": 1, "end_line": 2}).status_code == 404


def test_related_files(client, fixture_repo):
    path, _ = fixture_repo
    repo = _register(client, path)
    _index(client, repo["id"])
    rel = client.get(f"/api/repositories/{repo['id']}/related-files", params={"path": "src/export.py"}).json()
    assert {i["path"] for i in rel["imports"]} == {"src/authz.py"}
    authz = client.get(f"/api/repositories/{repo['id']}/related-files", params={"path": "src/authz.py"}).json()
    assert {"src/app.py", "src/export.py", "src/middleware.py"} <= {i["path"] for i in authz["imported_by"]}
    assert any(c["path"] == "src/app.py" for c in authz["co_changed"])
    util = client.get(f"/api/repositories/{repo['id']}/related-files", params={"path": "web/util.js"}).json()
    assert [i["path"] for i in util["imports"]] == ["web/client.ts"]


def test_incremental_reparse_and_exclusion(client, fixture_repo):
    path, _ = fixture_repo
    repo = _register(client, path)
    _index(client, repo["id"])
    (path / "src" / "cache.py").write_text("def only_this():\n    return 1\n", encoding="utf-8")
    (path / "src" / "newmod.py").write_text("class Fresh:\n    def go(self):\n        pass\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-m", "Rewrite cache and add newmod")
    job = _index(client, repo["id"])
    assert job["stats"]["mode"] == "incremental"
    assert [s["qualified_name"] for s in _symbols(client, repo["id"], path="src/cache.py")] == ["only_this"]
    assert {s["qualified_name"] for s in _symbols(client, repo["id"], path="src/newmod.py")} == {"Fresh", "Fresh.go"}
    assert _symbols(client, repo["id"], q="NoteCache") == []

    # Excluding a directory removes its symbols.
    r = client.patch(f"/api/repositories/{repo['id']}", json={"exclude_patterns": ["web/**"]})
    assert r.status_code == 200, r.text
    _index(client, repo["id"], full=True)
    assert _symbols(client, repo["id"], path="web/client.ts") == []


def test_unchanged_reindex_reconciles_stale_files(client, fixture_repo):
    """Files stored before a processor existed, or affected by edited exclusions, are fixed without new commits."""
    import uuid

    from sqlalchemy import delete, update

    from app.db.models import DocChunk, File, Symbol
    from app.db.session import session_scope

    path, _ = fixture_repo
    repo = _register(client, path)
    _index(client, repo["id"])
    rid = uuid.UUID(repo["id"])
    # Simulate an index produced by a version without the parser and document chunker.
    with session_scope() as s:
        s.execute(delete(Symbol).where(Symbol.repository_id == rid))
        s.execute(delete(DocChunk).where(DocChunk.repository_id == rid))
        s.execute(update(File).where(File.repository_id == rid).values(parse_status="stored"))
    r = client.patch(f"/api/repositories/{repo['id']}", json={"exclude_patterns": ["web/**"]})
    assert r.status_code == 200, r.text

    job = _index(client, repo["id"])
    assert job["stats"]["mode"] == "unchanged"
    assert job["stats"]["files_reconciled"] > 0
    assert _one(client, repo["id"], "check_permission")["path"] == "src/authz.py"
    assert _symbols(client, repo["id"], path="web/client.ts") == []
    assert client.get(f"/api/repositories/{repo['id']}").json()["counts"]["doc_chunks"] > 0

    # Once reconciled, another run has nothing to do.
    again = _index(client, repo["id"])
    assert again["stats"]["files_reconciled"] == 0 and again["stats"]["files_processed"] == 0
