"""Sends CAD code to the worker container and gets a checked STL back."""

import base64

import requests


class BuildFailed(Exception):
    """The code is at fault, so GPT can try to fix it."""


class WorkerUnavailable(Exception):
    """The worker is at fault, so asking GPT again would not help."""


class WorkerClient:
    def __init__(self, url, session=None):
        self._url = url.rstrip("/")
        self._http = session or requests

    def is_up(self):
        try:
            return self._http.get(self._url + "/health", timeout=2).status_code == 200
        except requests.RequestException:
            return False

    def slicer(self, endpoint, payload):
        try:
            response = self._http.post(f"{self._url}/{endpoint}", json=payload, timeout=(5, 210))
            if response.ok and response.headers.get("Content-Type") == "text/x.gcode":
                return response.content
            body = response.json()
        except (requests.RequestException, ValueError):
            raise WorkerUnavailable("Cannot reach PrusaSlicer. Check the worker container.") from None
        if not response.ok or endpoint == "slice":
            raise BuildFailed(body.get("error", "Slicing failed."))
        return body

    def build(self, code, bed, expected_size=None, part_count=1):
        payload = {"code": code, "bed": bed, "part_count": part_count}
        if expected_size and all(v > 0 for v in expected_size):
            payload["expected_size"] = expected_size
        try:
            response = self._http.post(self._url + "/build", json=payload, timeout=(5, 180))
            body = response.json()
        except (requests.RequestException, ValueError):
            raise WorkerUnavailable(
                "The CAD worker is not answering. Check that its container is running."
            ) from None
        if body.get("ok"):
            return base64.b64decode(body["stl"]), body["report"]
        if response.status_code == 200:
            raise BuildFailed(body.get("error") or "The code could not be built.")
        raise WorkerUnavailable(f"The CAD worker refused the request: {body.get('error')}")
