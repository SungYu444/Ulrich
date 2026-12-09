"""Document chunking (unit) and documentation ingestion with provenance (integration)."""

from __future__ import annotations

from app.documents.chunking import MAX_CHARS, chunk_document, classify
from tests.test_ingestion import _git, _index, _register


def test_markdown_sections_breadcrumbs_and_lines():
    text = "# Title\n\nIntro line.\n\n## Part A\n\nAlpha.\n\n### Sub\n\nDeep.\n\n## Part B\nBeta.\n"
    doc = chunk_document("docs/guide.md", "markdown", text)
    assert doc.title == "Title" and doc.kind == "doc"
    got = [(c.heading, c.heading_path, c.start_line, c.end_line, c.text) for c in doc.chunks]
    assert got == [
        ("Title", ["Title"], 1, 3, "Intro line."),
        ("Part A", ["Title", "Part A"], 5, 7, "Alpha."),
        ("Sub", ["Title", "Part A", "Sub"], 9, 11, "Deep."),
        ("Part B", ["Title", "Part B"], 13, 14, "Beta."),
    ]
    assert len({c.content_hash for c in doc.chunks}) == 4


def test_headings_inside_code_fences_are_not_sections():
    text = "# Doc\n\n```bash\n# not a heading\necho hi\n```\n\n## Real\nbody\n"
    doc = chunk_document("README.md", "markdown", text)
    assert [c.heading for c in doc.chunks] == ["Doc", "Real"]
    assert "# not a heading" in doc.chunks[0].text
    assert doc.kind == "readme"


def test_setext_and_rst_and_plain_text():
    md = chunk_document("a.md", "markdown", "Top\n===\n\ntext\n\nNext\n----\nmore\n")
    assert [(c.heading, c.level) for c in md.chunks] == [("Top", 1), ("Next", 2)]
    rst = chunk_document("docs/index.rst", "rst", "=====\nTitle\n=====\n\nIntro\n\nUsage\n-----\n\nRun it.\n")
    assert rst.title == "Title"
    assert [(c.heading, c.heading_path, c.start_line) for c in rst.chunks] == [
        ("Title", ["Title"], 2), ("Usage", ["Title", "Usage"], 7)]
    txt = chunk_document("NOTES.txt", "text", "line one\nline two\n")
    assert len(txt.chunks) == 1 and txt.chunks[0].start_line == 1 and txt.chunks[0].end_line == 2


def test_large_section_split_on_paragraphs_without_breaking_fences():
    para = ("word " * 100).strip()
    fence = "```\n" + "\n\n".join(f"code {i}" for i in range(5)) + "\n```"
    body = "\n\n".join([para] * 4 + [fence] + [para] * 4)
    doc = chunk_document("big.md", "markdown", "# Big\n\n" + body + "\n")
    assert len(doc.chunks) > 1
    assert all(len(c.text) <= MAX_CHARS + 600 for c in doc.chunks)
    assert all(c.heading == "Big" for c in doc.chunks)
    assert sum(c.text.count("```") for c in doc.chunks) == 2
    assert all(c.text.count("```") % 2 == 0 for c in doc.chunks)  # the fence stays in one chunk
    for a, b in zip(doc.chunks, doc.chunks[1:], strict=False):
        assert a.end_line < b.start_line


def test_adr_classification_and_status():
    fm = chunk_document("t.md", "markdown", "---\nname: Bug\ntitle: ''\nabout: x\n---\n\nBody\n")
    assert fm.title == "t.md"  # empty front-matter title must not swallow the next line
    fm = chunk_document("t.md", "markdown", "---\ntitle: \"Real Title\"\n---\n\n# H\n")
    assert fm.title == "Real Title"
    assert classify("docs/adr/0001-x.md") == "adr"
    assert classify("doc/decisions/use-postgres.md") == "adr"
    assert classify("CHANGELOG.md") == "changelog"
    assert classify("docs/design/cache.md") == "design"
    doc = chunk_document("docs/adr/0003-x.md", "markdown", "# ADR 3\n\n## Status\n\nSuperseded by ADR 4\n")
    assert doc.meta == {"status": "superseded"}
    doc = chunk_document("docs/adr/0004-x.md", "markdown", "# ADR 4\n\nStatus: Accepted\n")
    assert doc.meta == {"status": "accepted"}


def test_fixture_documents_indexed_with_provenance(client, fixture_repo):
    path, shas = fixture_repo
    repo = _register(client, path)
    assert _index(client, repo["id"])["status"] == "succeeded"
    rid = repo["id"]

    docs = {d["path"]: d for d in client.get(f"/api/repositories/{rid}/documents").json()}
    assert set(docs) >= {"README.md", "docs/adr/0001-decorator-authorization.md",
                         "docs/adr/0002-manual-permission-check-for-export.md", "docs/configuration.md"}
    adr2 = docs["docs/adr/0002-manual-permission-check-for-export.md"]
    assert adr2["kind"] == "adr" and adr2["status"] == "accepted"
    assert adr2["title"] == "ADR 0002: Manual permission check for streaming export"
    assert len(adr2["commit_sha"]) == 40  # snapshot revision the content was read at
    adrs = client.get(f"/api/repositories/{rid}/documents", params={"kind": "adr"}).json()
    assert {d["kind"] for d in adrs} == {"adr"} and len(adrs) == 2

    chunks = client.get(f"/api/repositories/{rid}/documents/chunks", params={"path": adr2["path"]}).json()
    decision = next(c for c in chunks if c["heading"] == "Decision")
    assert decision["heading_path"] == [adr2["title"], "Decision"]
    assert "check_permission(request.user" in decision["content"]
    # Line numbers point at the real file content.
    src = (path / adr2["path"]).read_text().splitlines()
    assert src[decision["start_line"] - 1] == "## Decision"
    assert src[decision["end_line"] - 1].strip() != ""
    one = client.get(f"/api/repositories/{rid}/documents/chunks/{decision['id']}").json()
    assert one["content_hash"] == decision["content_hash"]

    files = {f["path"]: f for f in client.get(f"/api/repositories/{rid}/files").json()}
    assert files["README.md"]["parse_status"] == "chunked"

    config = client.get(f"/api/repositories/{rid}/documents/chunks", params={"path": "docs/configuration.md"}).json()
    assert all("ghp_" not in c["content"] for c in config)  # secret redacted on output

    assert client.get(f"/api/repositories/{rid}/documents/chunks", params={"path": "nope.md"}).status_code == 404
    assert client.get(f"/api/repositories/{rid}/documents/chunks",
                      params={"path": "../etc/passwd"}).status_code in (400, 422)


def test_document_updates_are_incremental_and_respect_exclusions(client, fixture_repo):
    path, _ = fixture_repo
    repo = _register(client, path, exclude_patterns=["docs/private/**"])
    rid = repo["id"]
    assert _index(client, rid)["status"] == "succeeded"

    (path / "docs" / "private").mkdir(parents=True)
    (path / "docs" / "private" / "secret.md").write_text("# Private\n\nnot indexed\n")
    readme = path / "README.md"
    readme.write_text(readme.read_text() + "\n## Caching\n\nNotes are cached for a short time.\n")
    _git(path, "add", "-A")
    _git(path, "commit", "-m", "Document caching", when="2024-06-01T00:00:00+00:00")
    head = _git(path, "rev-parse", "HEAD")

    job = _index(client, rid)
    assert job["status"] == "succeeded" and job["stats"]["mode"] == "incremental"
    readme_chunks = client.get(f"/api/repositories/{rid}/documents/chunks", params={"path": "README.md"}).json()
    assert readme_chunks[-1]["heading"] == "Caching" and readme_chunks[-1]["commit_sha"] == head
    assert [c["ordinal"] for c in readme_chunks] == list(range(len(readme_chunks)))
    paths = {d["path"] for d in client.get(f"/api/repositories/{rid}/documents").json()}
    assert "docs/private/secret.md" not in paths
    adr1 = client.get(f"/api/repositories/{rid}/documents/chunks",
                      params={"path": "docs/adr/0001-decorator-authorization.md"}).json()
    assert adr1[0]["commit_sha"] != head  # unchanged docs keep their original revision
