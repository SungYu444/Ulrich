"""Read-only GitHub REST client: pagination via Link headers, rate-limit handling, GET only.

Security properties:
  * Only GET requests are possible; there is no code path that writes to GitHub.
  * The token is only ever sent to the configured API origin. Pagination ``Link`` URLs pointing to a
    different origin are rejected, and redirects are not followed.
  * The token is never logged or included in error messages.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.logging_setup import get_logger

log = get_logger(__name__)

_LINK_RE = re.compile(r'<([^>]+)>;\s*rel="([^"]+)"')
_NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,99})$")
API_VERSION = "2022-11-28"


class GitHubError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class RateLimitError(GitHubError):
    def __init__(self, message: str, reset_at: datetime | None):
        super().__init__(message, 403)
        self.reset_at = reset_at


@dataclass
class RateLimit:
    remaining: int | None = None
    reset_at: datetime | None = None


def parse_links(header: str | None) -> dict[str, str]:
    return {rel: url for url, rel in _LINK_RE.findall(header or "")}


class GitHubClient:
    def __init__(self, api_url: str, token: str | None = None, *, timeout: float = 30.0, max_pages: int = 50,
                 max_rate_wait: float = 90.0, max_retries: int = 3,
                 sleep: Callable[[float], None] = time.sleep, transport: httpx.BaseTransport | None = None):
        parts = urlsplit(api_url.rstrip("/"))
        if parts.scheme != "https" and parts.hostname not in ("localhost", "127.0.0.1"):
            raise ValueError("GitHub API URL must use https")
        self.api_url = api_url.rstrip("/")
        self._origin = (parts.scheme, parts.netloc.lower())
        self.max_pages = max_pages
        self.max_rate_wait = max_rate_wait
        self.max_retries = max_retries
        self.sleep = sleep
        self.rate = RateLimit()
        self.requests_made = 0
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": API_VERSION,
                   "User-Agent": "developer-knowledge-archaeologist"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.authenticated = bool(token)
        self._http = httpx.Client(headers=headers, timeout=timeout, follow_redirects=False, transport=transport)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> GitHubClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- low level ---------------------------------------------------------------------------------
    def _url(self, path_or_url: str) -> str:
        if path_or_url.startswith("/"):
            return self.api_url + path_or_url
        parts = urlsplit(path_or_url)
        if (parts.scheme, parts.netloc.lower()) != self._origin:
            raise GitHubError("Refusing to follow a URL outside the configured GitHub API origin")
        return path_or_url

    def _record_rate(self, resp: httpx.Response) -> None:
        rem, reset = resp.headers.get("x-ratelimit-remaining"), resp.headers.get("x-ratelimit-reset")
        if rem is not None and rem.isdigit():
            self.rate.remaining = int(rem)
        if reset is not None and reset.isdigit():
            self.rate.reset_at = datetime.fromtimestamp(int(reset), UTC)

    def _wait_seconds(self, resp: httpx.Response) -> float | None:
        """Seconds to wait if the response is a rate-limit response, else None."""
        if resp.status_code not in (403, 429):
            return None
        retry_after = resp.headers.get("retry-after")
        if retry_after and retry_after.isdigit():
            return float(retry_after)
        if resp.headers.get("x-ratelimit-remaining") == "0" and self.rate.reset_at:
            return max(0.0, (self.rate.reset_at - datetime.now(UTC)).total_seconds()) + 1
        if resp.status_code == 429 or "rate limit" in resp.text.lower():
            return 60.0  # secondary rate limit without a hint: GitHub recommends waiting >= 1 minute
        return None

    def get(self, path_or_url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        url = self._url(path_or_url)
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._http.get(url, params=params)
            except httpx.TransportError as exc:
                if attempt >= self.max_retries:
                    raise GitHubError(f"GitHub request failed: {type(exc).__name__}") from None
                self.sleep(2 ** attempt)
                continue
            self.requests_made += 1
            self._record_rate(resp)
            wait = self._wait_seconds(resp)
            if wait is not None:
                if wait > self.max_rate_wait or attempt >= self.max_retries:
                    raise RateLimitError(f"GitHub rate limit reached (would need to wait {int(wait)}s)",
                                         self.rate.reset_at)
                log.warning("github_rate_limited", wait_seconds=wait, attempt=attempt)
                self.sleep(wait)
                continue
            if resp.status_code >= 500 and attempt < self.max_retries:
                self.sleep(2 ** attempt)
                continue
            if resp.status_code >= 300:
                msg = {401: "GitHub authentication failed (check GITHUB_TOKEN)",
                       403: "GitHub denied access", 404: "GitHub resource not found (or not visible to the token)"}
                raise GitHubError(msg.get(resp.status_code, f"GitHub returned HTTP {resp.status_code}"
                                          + (" (redirects are not followed)" if resp.status_code < 400 else "")),
                                  resp.status_code)
            return resp
        raise GitHubError("GitHub request failed after retries")

    def paginate(self, path: str, params: dict[str, Any] | None = None,
                 stop: Callable[[dict[str, Any]], bool] | None = None) -> Iterator[dict[str, Any]]:
        """Yields items across pages. ``stop(item)`` returning True ends iteration early."""
        url: str | None = path
        query = {"per_page": 100, **(params or {})}
        pages = 0
        while url and pages < self.max_pages:
            resp = self.get(url, params=query if pages == 0 else None)
            pages += 1
            data = resp.json()
            items = data if isinstance(data, list) else data.get("items", [])
            for item in items:
                if stop is not None and stop(item):
                    return
                yield item
            url = parse_links(resp.headers.get("link")).get("next")
        if url:
            log.warning("github_max_pages_reached", path=path, max_pages=self.max_pages)

    # -- endpoints ---------------------------------------------------------------------------------
    @staticmethod
    def _repo_path(owner: str, repo: str) -> str:
        if not (_NAME_RE.match(owner) and _NAME_RE.match(repo)):
            raise ValueError("Invalid GitHub owner/repository name")
        return f"/repos/{owner}/{repo}"

    def repository(self, owner: str, repo: str) -> dict[str, Any]:
        return self.get(self._repo_path(owner, repo)).json()

    def pulls_updated_since(self, owner: str, repo: str, since: datetime | None) -> Iterator[dict[str, Any]]:
        # The pulls endpoint has no ``since``: sort by updated desc and stop at the watermark.
        def stop(item: dict[str, Any]) -> bool:
            return since is not None and parse_ts(item["updated_at"]) < since

        return self.paginate(self._repo_path(owner, repo) + "/pulls",
                             {"state": "all", "sort": "updated", "direction": "desc"}, stop=stop)

    def issues_since(self, owner: str, repo: str, since: datetime | None) -> Iterator[dict[str, Any]]:
        params: dict[str, Any] = {"state": "all", "sort": "updated", "direction": "asc"}
        if since:
            params["since"] = iso(since)
        return self.paginate(self._repo_path(owner, repo) + "/issues", params)

    def issue_comments_since(self, owner: str, repo: str, since: datetime | None) -> Iterator[dict[str, Any]]:
        params: dict[str, Any] = {"sort": "updated", "direction": "asc"}
        if since:
            params["since"] = iso(since)
        return self.paginate(self._repo_path(owner, repo) + "/issues/comments", params)

    def review_comments_since(self, owner: str, repo: str, since: datetime | None) -> Iterator[dict[str, Any]]:
        params: dict[str, Any] = {"sort": "updated", "direction": "asc"}
        if since:
            params["since"] = iso(since)
        return self.paginate(self._repo_path(owner, repo) + "/pulls/comments", params)

    def pull_commits(self, owner: str, repo: str, number: int) -> Iterator[dict[str, Any]]:
        return self.paginate(self._repo_path(owner, repo) + f"/pulls/{int(number)}/commits")

    def pull_reviews(self, owner: str, repo: str, number: int) -> Iterator[dict[str, Any]]:
        return self.paginate(self._repo_path(owner, repo) + f"/pulls/{int(number)}/reviews")


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
