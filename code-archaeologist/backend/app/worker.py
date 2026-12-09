"""Job worker: runs in-process (thread) or standalone via ``python -m app.worker``."""

from __future__ import annotations

import signal
import threading
import time

from app.config import Settings, get_settings
from app.db.session import session_scope
from app.jobs import claim_next, recover_stale, run_job
from app.logging_setup import configure_logging, get_logger

log = get_logger(__name__)


def run_maintenance(settings: Settings) -> None:
    from app.maintenance import apply_retention

    with session_scope() as s:
        recovered = recover_stale(s, settings.job_stale_seconds, settings.job_max_attempts)
        if recovered:
            log.warning("jobs_recovered", count=recovered)
    apply_retention(settings)


def work_once() -> bool:
    """Claims and runs at most one job. Returns True if a job was run."""
    with session_scope() as s:
        job_id = claim_next(s)
    if job_id is None:
        return False
    log.info("job_started", job_id=str(job_id))
    status = run_job(job_id)
    log.info("job_finished", job_id=str(job_id), status=status)
    return True


class BackgroundWorker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="job-worker", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._thread.join(timeout)

    def _loop(self) -> None:
        last_maintenance = 0.0
        while not self._stop.is_set():
            try:
                if time.monotonic() - last_maintenance > 60:
                    run_maintenance(self.settings)
                    last_maintenance = time.monotonic()
                if work_once():
                    continue
            except Exception as exc:  # keep the worker alive on DB outages
                log.warning("worker_loop_error", error=f"{type(exc).__name__}: {exc}")
            self._stop.wait(self.settings.worker_poll_seconds)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    worker = BackgroundWorker(settings)
    signal.signal(signal.SIGINT, lambda *_: worker._stop.set())
    signal.signal(signal.SIGTERM, lambda *_: worker._stop.set())
    log.info("worker_started")
    worker._loop()


if __name__ == "__main__":
    main()
