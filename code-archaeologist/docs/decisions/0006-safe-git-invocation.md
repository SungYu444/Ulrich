# ADR 0006: Safe Git invocation for untrusted repositories

- Status: Accepted
- Date: 2026-12-09

## Decision

- Git is invoked only via `subprocess` argument arrays (`shell=False`) through one wrapper.
- Every invocation sets: `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=<null device>`,
  `GIT_TERMINAL_PROMPT=0`, `GIT_OPTIONAL_LOCKS=0`, and command-line config overrides
  `core.hooksPath=<null device>`, `core.fsmonitor=false`, `core.pager=cat`, `diff.external=`,
  `safe.directory=<repo>`, `protocol.allow=never`. Diff/log calls pass `--no-ext-diff --no-textconv`.
- Content is read from the object database (`git ls-tree`, `git cat-file --batch`) at a specific
  commit. The working tree is never checked out or modified, so smudge/clean filters, hooks, and
  build scripts are never run. Symlinks (mode `120000`) and submodules (`160000`) are skipped.
- Every call has a timeout and an output byte cap; refs and paths passed as arguments are
  validated and separated from options with `--end-of-options` / `--`.

## Consequences

Repository-local configuration cannot cause command execution through the commands we use.
