"""Runs one slow task at a time in the background, so the page can show progress."""

import threading
import uuid


class Busy(Exception):
    pass


class Cancelled(Exception):
    pass


class Jobs:
    def __init__(self, explain):
        """explain(exception) returns the message to show the user."""
        self._explain = explain
        self._lock = threading.Lock()
        self._job = None

    def start(self, work):
        """work(progress) returns the result. progress(text) raises Cancelled after a cancel."""
        with self._lock:
            if self._job and self._job["state"] == "running":
                raise Busy("Another part is being made. Wait for it to finish or cancel it.")
            job = {
                "id": uuid.uuid4().hex,
                "state": "running",
                "progress": "Starting",
                "result": None,
                "error": None,
            }
            self._job = job
        threading.Thread(target=self._run, args=(job, work), daemon=True).start()
        return job["id"]

    def _run(self, job, work):
        def progress(text):
            with self._lock:
                if job["state"] != "running":
                    raise Cancelled()
                job["progress"] = text

        try:
            result = work(progress)
            update = {"state": "done", "result": result}
        except Cancelled:
            return
        except Exception as e:
            update = {"state": "failed", "error": self._explain(e)}
        with self._lock:
            if job["state"] == "running":
                job.update(update)

    def get(self, job_id):
        with self._lock:
            return dict(self._job) if self._job and self._job["id"] == job_id else None

    def cancel(self, job_id):
        with self._lock:
            if self._job and self._job["id"] == job_id and self._job["state"] == "running":
                self._job["state"] = "cancelled"
