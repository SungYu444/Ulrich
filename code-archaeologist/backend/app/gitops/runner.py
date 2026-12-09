"""Hardened Git subprocess wrapper (ADR 0006).

All Git access goes through :class:`GitRunner`. Commands are argument arrays, never shell strings.
Repository configuration that could execute programs (hooks, fsmonitor, external diff, textconv,
pagers) is neutralized via environment and command-line configuration overrides.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
from pathlib import Path

SHA_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
# Conservative ref name policy (subset of git check-ref-format), never starting with '-'.
REF_RE = re.compile(r"^(?!-)(?!.*\.\.)(?!.*//)(?!.*@\{)[A-Za-z0-9._/+-]{1,200}(?<!\.lock)(?<![./])$")


class GitError(RuntimeError):
    pass


class GitTimeout(GitError):
    pass


class GitOutputTooLarge(GitError):
    pass


def validate_ref(ref: str) -> str:
    if not (SHA_RE.match(ref) or REF_RE.match(ref)):
        raise GitError(f"Invalid ref name: {ref!r}")
    return ref


def validate_sha(sha: str) -> str:
    if not SHA_RE.match(sha):
        raise GitError(f"Invalid commit id: {sha!r}")
    return sha


def _safe_env() -> dict[str, str]:
    keep = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG", "LC_ALL")
    env = {k: v for k, v in os.environ.items() if k in keep}
    env.update({
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_ASKPASS": "",
        "SSH_ASKPASS": "",
        "GIT_PAGER": "cat",
        "PAGER": "cat",
    })
    return env


class GitRunner:
    def __init__(self, repo_path: Path | str, timeout: float = 300, max_output_bytes: int = 512 * 1024 * 1024):
        self.repo_path = Path(repo_path)
        self.timeout = timeout
        self.max_output_bytes = max_output_bytes
        self._env = _safe_env()
        safe_dir = self.repo_path.as_posix()
        self._prefix = [
            "git", "-C", str(self.repo_path),
            "-c", f"core.hooksPath={os.devnull}",
            "-c", "core.fsmonitor=false",
            "-c", "core.pager=cat",
            "-c", "core.quotePath=false",
            "-c", "core.untrackedCache=false",
            "-c", "diff.external=",
            "-c", "log.showSignature=false",
            "-c", "protocol.allow=never",
            "-c", f"safe.directory={safe_dir}",
            "--no-pager",
        ]

    def run(self, *args: str, input_bytes: bytes | None = None, timeout: float | None = None,
            max_output: int | None = None, ok_codes: tuple[int, ...] = (0,)) -> bytes:
        cmd = [*self._prefix, *args]
        limit = max_output or self.max_output_bytes
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self._env, shell=False)
        out_chunks: list[bytes] = []
        err_chunks: list[bytes] = []
        state = {"size": 0, "overflow": False}

        def _read_out() -> None:
            assert proc.stdout is not None
            while chunk := proc.stdout.read(65536):
                state["size"] += len(chunk)
                if state["size"] > limit:
                    state["overflow"] = True
                    proc.kill()
                    break
                out_chunks.append(chunk)

        def _read_err() -> None:
            assert proc.stderr is not None
            data = proc.stderr.read(65536)
            if data:
                err_chunks.append(data)
            proc.stderr.read()  # drain

        def _write_in() -> None:
            assert proc.stdin is not None
            try:
                proc.stdin.write(input_bytes or b"")
            except (BrokenPipeError, OSError):
                pass
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass

        threads = [threading.Thread(target=_read_out, daemon=True), threading.Thread(target=_read_err, daemon=True)]
        if input_bytes is not None:
            threads.append(threading.Thread(target=_write_in, daemon=True))
        for t in threads:
            t.start()
        try:
            proc.wait(timeout=timeout or self.timeout)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            proc.wait()
            raise GitTimeout(f"git {args[0] if args else ''} timed out") from exc
        finally:
            for t in threads:
                t.join(5)
        if state["overflow"]:
            raise GitOutputTooLarge(f"git {args[0] if args else ''} output exceeded {limit} bytes")
        if proc.returncode not in ok_codes:
            err = b"".join(err_chunks).decode("utf-8", "replace").strip()[:500]
            raise GitError(f"git {args[0] if args else ''} failed ({proc.returncode}): {err}")
        return b"".join(out_chunks)

    def text(self, *args: str, **kw) -> str:
        return self.run(*args, **kw).decode("utf-8", "replace")
