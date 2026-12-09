# Developer Knowledge Archaeologist for VS Code

A thin VS Code client for the Developer Knowledge Archaeologist backend. Select code, right-click,
and choose **Explain Historical Context**. The extension sends the repository, file and line range
to `POST /api/investigations` and shows the evidence-grounded result beside the editor. Citations
open the matching page of the web UI (or GitHub) in your browser.

All retrieval and reasoning run in the backend; the extension contains none of that logic.

## Requirements

- A running backend (see `../docs/setup.md`). The repository you are editing must be
  **registered and indexed** there, at the same local path that VS Code opens.
- The web UI, if you want citations to open in the browser.

## Usage

1. Open a file from a registered repository.
2. Select the lines you care about. With no selection, the current line is used.
3. Right-click and choose **Explain Historical Context**, or run it from the Command Palette.
4. Edit the pre-filled question, then press Enter.

The result view shows:
- the confidence class, with uncertainty never hidden;
- the current implementation and the documented rationale, each claim with its citations;
- the commits that changed the code, with their PRs and issues;
- the unknowns and the evidence list.

Answers describe the **indexed commit**. Unsaved or uncommitted edits are not seen; re-index the
repository to include new commits.

## Settings

| Setting | Default | Purpose |
|---|---|---|
| `codeArchaeologist.backendUrl` | `http://127.0.0.1:8000` | API base URL |
| `codeArchaeologist.webUrl` | `http://127.0.0.1:5173` | Web UI base URL used for citation links |
| `codeArchaeologist.defaultQuestion` | `Why is this code implemented this way?` | Pre-filled question |
| `codeArchaeologist.requestTimeoutSeconds` | `120` | Investigation request timeout |

For a shared deployment (`DEPLOYMENT_MODE=shared`), run **Code Archaeologist: Set API Key**. The
key is kept in VS Code's secret storage, never in settings.

## Security

- The extension sends only the repository id, the relative file path, the line range and your
  question. No file content is sent; the backend reads the indexed repository itself.
- The result view runs with a strict Content Security Policy and a per-render nonce. All
  repository-derived text is HTML-escaped.
- Links are opened by the extension only when they point to the configured web UI origin or to
  `https://github.com`. Anything else is refused.
- Investigations always use the deterministic narrator. Cloud LLM use stays a backend-side,
  opt-in decision.

## Development

```powershell
npm install
npm run build
npm test                      # unit tests; set CA_BACKEND_URL to also run the live API test
# Real extension-host tests (needs a backend with the fixture repository indexed):
$env:CA_BACKEND_URL = "http://127.0.0.1:8000"
$env:VSCODE_EXECUTABLE = "$env:LOCALAPPDATA\Programs\Microsoft VS Code\Code.exe"   # optional; otherwise downloaded
npm run test:vscode
```

To try it interactively, open this folder in VS Code and press F5 (Run Extension). Packaging is
done with `npx @vscode/vsce package`. The extension is not published to the Marketplace.
