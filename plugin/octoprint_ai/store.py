"""Keeps every version of every part on disk.

<folder>/<project id>/project.json
<folder>/<project id>/v1/{prompt.txt, model.scad, model.stl, report.json, version.json}
"""

import json
import os
import re
import shutil
import threading
import time
import uuid

_ID = re.compile(r"[0-9a-f]{32}")
FILES = ("model.scad", "model.stl")


class NotFound(Exception):
    pass


class Store:
    def __init__(self, folder):
        self._folder = folder
        self._lock = threading.RLock()
        os.makedirs(folder, exist_ok=True)

    def _project_path(self, project_id):
        if not isinstance(project_id, str) or not _ID.fullmatch(project_id):
            raise NotFound("No such project")
        path = os.path.join(self._folder, project_id)
        if not os.path.isfile(os.path.join(path, "project.json")):
            raise NotFound("No such project")
        return path

    def _version_path(self, project_id, number):
        path = os.path.join(self._project_path(project_id), f"v{int(number)}")
        if not os.path.isfile(os.path.join(path, "version.json")):
            raise NotFound("No such version")
        return path

    def add_version(self, stl, code, report, prompt, details, project_id=None):
        """Starts a new project when project_id is None. Returns (project id, version number)."""
        with self._lock:
            now = time.time()
            if project_id is None:
                project_id = uuid.uuid4().hex
                path = os.path.join(self._folder, project_id)
                os.makedirs(path)
                _write_json(path, "project.json", {"title": details["title"], "created": now})
            path = self._project_path(project_id)
            number = max(self._numbers(path), default=0) + 1

            # Built under another name first, so a crash cannot leave half a version behind.
            temporary = os.path.join(path, f"new-{uuid.uuid4().hex}")
            os.makedirs(temporary)
            _write(temporary, "prompt.txt", prompt.encode("utf-8"))
            _write(temporary, "model.scad", code.encode("utf-8"))
            _write(temporary, "model.stl", stl)
            _write_json(temporary, "report.json", report)
            _write_json(
                temporary,
                "version.json",
                {**details, "number": number, "created": now, "approved": None},
            )
            os.replace(temporary, os.path.join(path, f"v{number}"))
            return project_id, number

    def version(self, project_id, number):
        path = self._version_path(project_id, number)
        return {
            **_read_json(path, "version.json"),
            "prompt": _read(path, "prompt.txt").decode("utf-8"),
            "code": _read(path, "model.scad").decode("utf-8"),
            "report": _read_report(path),
        }

    def file(self, project_id, number, name):
        if name not in FILES:
            raise NotFound("No such file")
        return _read(self._version_path(project_id, number), name)

    def project(self, project_id):
        path = self._project_path(project_id)
        return {
            **_read_json(path, "project.json"),
            "id": project_id,
            "versions": [self.version(project_id, n) for n in self._numbers(path)],
        }

    def projects(self):
        found = []
        for project_id in os.listdir(self._folder):
            try:
                path = self._project_path(project_id)
                found.append(
                    {
                        **_read_json(path, "project.json"),
                        "id": project_id,
                        "versions": len(self._numbers(path)),
                    }
                )
            except (NotFound, ValueError):
                continue
        return sorted(found, key=lambda p: p["created"], reverse=True)

    def approved_models(self):
        with self._lock:
            models = []
            for project in self.projects():
                path = self._project_path(project["id"])
                for number in reversed(self._numbers(path)):
                    version = os.path.join(path, f"v{number}")
                    info = _read_json(version, "version.json")
                    if info["approved"] and _read_report(version).get("passed"):
                        models.append(dict(project=project["id"], number=number, title=info["title"]))
            return models

    def approve(self, project_id, number):
        """Raises ValueError if the version did not pass its checks."""
        with self._lock:
            path = self._version_path(project_id, number)
            if not _read_report(path).get("passed"):
                raise ValueError("This version did not pass its checks, so it cannot be approved.")
            details = _read_json(path, "version.json")
            details["approved"] = time.time()
            _write_json(path, "version.json", details)

    def delete(self, project_id):
        with self._lock:
            shutil.rmtree(self._project_path(project_id))

    @staticmethod
    def _numbers(path):
        return sorted(int(n[1:]) for n in os.listdir(path) if re.fullmatch(r"v\d+", n))


def _read(path, name):
    with open(os.path.join(path, name), "rb") as f:
        return f.read()


def _write(path, name, data):
    target = os.path.join(path, name)
    with open(target + ".tmp", "wb") as f:
        f.write(data)
    os.replace(target + ".tmp", target)


def _read_json(path, name):
    return json.loads(_read(path, name))


def _read_report(path):
    report = _read_json(path, "report.json")
    # Older reports treated below-bed geometry as a warning and recorded Z only as text.
    for check in report["checks"]:
        if (
            check["key"] == "on_bed"
            and not check["ok"]
            and not check["blocking"]
            and check["detail"].startswith("Lowest point is at z = -")
        ):
            check["blocking"] = True
            report["passed"] = False
    return report


def _write_json(path, name, data):
    _write(path, name, json.dumps(data, indent=2).encode("utf-8"))
