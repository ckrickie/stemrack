"""Runs worker processes one after the other and keeps their progress for the window."""

from __future__ import annotations

import json
import logging
import subprocess
import threading
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path

from . import library
from .paths import console_python, data_dir

log = logging.getLogger("stemrack")


class Jobs:
    def __init__(self):
        self.lock = threading.Condition()
        self.queue: deque[dict] = deque()
        self.now: dict | None = None
        self.recent: deque[dict] = deque(maxlen=20)
        self.proc: subprocess.Popen | None = None
        self.count = 0
        self.closing = self.hold = False
        threading.Thread(target=self._loop, daemon=True, name="jobs").start()

    def add(self, song_id: str, action: str, opts: dict) -> dict:
        with self.lock:
            for j in [self.now, *self.queue]:
                if j and j["song"] == song_id and j["action"] == action:
                    return j                             # pressed twice
            self.count += 1
            job = {"id": self.count, "song": song_id, "action": action, "opts": opts, "state": "waiting", "p": 0.0, "stage": "Waiting", "error": None,
                   "began": None, "left": None}
            self.queue.append(job)
            self.lock.notify()
            return job

    def snapshot(self) -> list[dict]:
        with self.lock:
            return [{k: v for k, v in j.items() if k not in ("opts", "began")} for j in [*self.recent, *([self.now] if self.now else []), *self.queue]]

    def cancel(self, song_id: str) -> bool:
        with self.lock:
            for j in list(self.queue):
                if j["song"] == song_id:
                    self.queue.remove(j)
                    j["state"] = "cancelled"
                    self.recent.append(j)
                    return True
            if self.now and self.now["song"] == song_id:
                self.now["state"] = "cancelled"
                if self.proc:
                    self.proc.kill()
                return True
        return False

    @contextmanager
    def paused(self):
        """Nothing starts while packages are being replaced. Gives False when something is running already."""
        with self.lock:
            free = self.now is None and not self.queue
            self.hold = free
        try:
            yield free
        finally:
            with self.lock:
                self.hold = False
                self.lock.notify()

    def stop(self) -> None:
        with self.lock:
            self.closing = True
            self.queue.clear()
            if self.proc:
                self.proc.kill()
            self.lock.notify()

    # ------------------------------------------------------------
    def _loop(self) -> None:
        while True:
            with self.lock:
                while (not self.queue or self.hold) and not self.closing:
                    self.lock.wait()
                if self.closing:
                    return
                job = self.now = self.queue.popleft()
                job["state"], job["stage"], job["began"] = "running", "Starting", time.time()
            try:
                self._run(job)
            except Exception as e:  # noqa: BLE001
                log.exception("Job failed")
                job["error"] = f"Could not start the worker: {e}"
            with self.lock:
                self.proc = None
                if job["state"] == "running":
                    job["state"] = "failed" if job["error"] else "done"
                self._settle(job)
                self.recent.append(job)
                self.now = None

    def _settle(self, job: dict) -> None:
        """Leave the song in a state the library can show."""
        try:
            if job["state"] == "failed" and job["action"] == "import":
                library.update(job["song"], status="failed", error=job["error"])
            elif job["state"] == "cancelled" and job["action"] == "import" and not self.closing:
                library.delete(job["song"])
        except KeyError:
            pass

    def _run(self, job: dict) -> None:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
        with open(data_dir() / "worker.log", "a", encoding="utf-8", errors="replace") as err:
            if err.tell() > 2_000_000:
                err.truncate(0)
            err.write(f"\n==== {time.strftime('%Y-%m-%d %H:%M:%S')} {job['action']} {job['song']}\n")
            err.flush()
            root = Path(__file__).resolve().parent.parent
            p = subprocess.Popen([console_python(), "-m", "stemrack.worker", job["song"], job["action"], json.dumps(job["opts"])], cwd=root,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err, creationflags=flags, text=True, encoding="utf-8", errors="replace")
            with self.lock:
                self.proc = p
                if job["state"] == "cancelled" or self.closing:
                    p.kill()
            finished, seen = False, None
            for line in p.stdout:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if "p" in m:
                    now = time.time()
                    if m["stage"] != job["stage"]:
                        seen = (now, m["p"])
                    job["p"], job["stage"] = m["p"], m["stage"]
                    if seen and m["p"] - seen[1] > 0.04 and now - seen[0] > 4:
                        job["left"] = round((1 - m["p"]) * (now - seen[0]) / (m["p"] - seen[1]))
                job["error"] = m.get("error") or job["error"]
                finished = finished or m.get("done", False)
            code = p.wait()
            if not finished and not job["error"] and job["state"] == "running":
                log.error("Worker ended with code %s", code)
                job["error"] = "The worker stopped unexpectedly, often from too little memory. The details are in the log (Settings, Open log)."
