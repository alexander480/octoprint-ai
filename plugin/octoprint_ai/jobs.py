"""Runs one slow task at a time in the background, so the page can show progress."""

import threading
import uuid

ACTIVE_STATES = ("running", "cancelling", "saving")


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
        self._usage = None

    def start(self, work, usage=None):
        """Run work(progress, begin_save). Both callbacks check for cancellation."""
        with self._lock:
            if self._job and self._job["state"] in ACTIVE_STATES:
                raise Busy("Another part is being made. Wait for it to finish.")
            job = {
                "id": uuid.uuid4().hex,
                "state": "running",
                "progress": "Starting",
                "result": None,
                "error": None,
            }
            self._job = job
            self._usage = usage
        threading.Thread(target=self._run, args=(job, work), daemon=True).start()
        return job["id"]

    def _run(self, job, work):
        def progress(text):
            with self._lock:
                if job["state"] == "cancelling":
                    raise Cancelled()
                job["progress"] = text

        def begin_save():
            with self._lock:
                if job["state"] == "cancelling":
                    raise Cancelled()
                job.update(state="saving", progress="Saving")

        try:
            result = work(progress, begin_save)
            update = {"state": "done", "result": result}
        except Cancelled:
            update = {"state": "cancelled"}
        except Exception as e:
            update = {"state": "failed", "error": self._explain(e)}
        with self._lock:
            job.update({"state": "cancelled"} if job["state"] == "cancelling" else update)

    def get(self, job_id):
        with self._lock:
            if not self._job or self._job["id"] != job_id:
                return None
            job = dict(self._job)
            if self._usage:
                job["usage"] = self._usage()
            return job

    def cancel(self, job_id):
        with self._lock:
            if self._job and self._job["id"] == job_id and self._job["state"] == "running":
                self._job.update(state="cancelling", progress="Cancelling")
