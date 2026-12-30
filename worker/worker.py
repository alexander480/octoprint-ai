"""Turns OpenSCAD source into a checked STL.

Runs AI-written code, so the container it lives in has no internet access, no
API key and no project files. See compose.yaml for the limits around it.
"""

import base64
import io
import json
import math
import os
import re
import signal
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import trimesh
import slicer

PORT = int(os.environ.get("WORKER_PORT", "8000"))
TIMEOUT_S = float(os.environ.get("WORKER_TIMEOUT_S", "60"))
MAX_REQUEST_BYTES = 512 * 1024
MAX_CODE_CHARS = 100_000
MAX_STL_BYTES = 40 * 1024 * 1024
MAX_LOG_CHARS = 4000

# Building uses a lot of memory, so extra requests wait their turn.
_build_slot = threading.Semaphore(1)

_STRIP = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', re.DOTALL)
_FILE_ACCESS = re.compile(r"\b(import|include|use|surface)\s*[(<]")


class BuildError(Exception):
    """The code did not produce a model. The message is safe to show and to send to GPT."""


def check_source(code):
    if not isinstance(code, str) or not code.strip():
        raise BuildError("The code is empty.")
    if len(code) > MAX_CODE_CHARS:
        raise BuildError("The code is too long.")
    match = _FILE_ACCESS.search(_STRIP.sub(" ", code))
    if match:
        raise BuildError(f"'{match.group(1)}' is not allowed. The code must not read other files.")


def run_openscad(code, timeout=None):
    timeout = TIMEOUT_S if timeout is None else timeout
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.join(folder, "model.scad")
        target = os.path.join(folder, "model.stl")
        with open(source, "w", encoding="utf-8") as f:
            f.write(code)

        process = subprocess.Popen(
            ["openscad", "-o", target, source],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=folder,
            start_new_session=True,
        )
        try:
            output, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise BuildError(
                f"Building took longer than {timeout:g} seconds. Simplify the model or lower $fn."
            ) from None

        log = output.decode("utf-8", "replace").replace(folder + os.sep, "")[-MAX_LOG_CHARS:]
        if process.returncode != 0 or not os.path.exists(target):
            raise BuildError(f"OpenSCAD could not build the code:\n{log.strip()}")
        if os.path.getsize(target) > MAX_STL_BYTES:
            raise BuildError("The model has too many triangles. Lower $fn.")
        with open(target, "rb") as f:
            return f.read(), log


def _check(key, label, ok, detail, blocking=True):
    return {"key": key, "label": label, "ok": bool(ok), "blocking": blocking, "detail": detail}


def _fits(mesh, bed):
    """Check the centered footprint, allowing a quarter turn on rectangular beds."""
    x, y, z = mesh.extents
    tolerance = 0.01
    if z > bed["z"] + tolerance:
        return False
    if bed.get("round"):
        center = mesh.bounds[:, :2].mean(axis=0)
        footprint = mesh.vertices[:, :2] - center
        radius = (bed["x"] + tolerance) / 2
        return bool((footprint ** 2).sum(axis=1).max() <= radius ** 2)
    return any(
        a <= bed["x"] + tolerance and b <= bed["y"] + tolerance for a, b in ((x, y), (y, x))
    )


def inspect(stl, bed, expected_size=None, part_count=1):
    mesh = trimesh.load(io.BytesIO(stl), file_type="stl")
    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        raise BuildError("The code ran, but it made an empty model.")

    size = [float(v) for v in mesh.extents]
    # An enclosed hollow is a separate surface with negative volume, not a loose part.
    parts = sum(1 for p in mesh.split(only_watertight=False) if not p.is_watertight or p.volume > 0)
    bottom = float(mesh.bounds[0][2])
    below_bed = bottom < -0.05
    size_text = " x ".join(f"{v:.1f}" for v in size)

    checks = [
        _check(
            "solid",
            "Solid, no holes in the surface",
            mesh.is_watertight and mesh.is_winding_consistent,
            "Closed surface" if mesh.is_watertight else "The surface has gaps, so it cannot be sliced reliably",
        ),
        _check(
            "parts",
            "Nothing loose",
            parts == part_count,
            f"{parts} separate part{'s' if parts != 1 else ''}, expected {part_count}",
        ),
        _check(
            "fits",
            "Fits the printer",
            _fits(mesh, bed),
            f"{size_text} mm in a {bed['x']:g} x {bed['y']:g} x {bed['z']:g} mm build volume",
        ),
        _check(
            "on_bed",
            "Sits on the bed",
            abs(bottom) <= 0.05,
            f"Lowest point is at z = {bottom:.2f} mm",
            blocking=below_bed,
        ),
    ]
    if expected_size:
        off = [abs(a - b) for a, b in zip(size, expected_size)]
        allowed = [max(0.5, 0.02 * b) for b in expected_size]
        checks.append(
            _check(
                "size",
                "Size matches the description",
                all(o <= a for o, a in zip(off, allowed)),
                f"Built {size_text} mm, described as "
                + " x ".join(f"{v:.1f}" for v in expected_size)
                + " mm",
                blocking=False,
            )
        )

    report = {
        "size_mm": [round(v, 3) for v in size],
        "volume_cm3": round(abs(float(mesh.volume)) / 1000, 3) if mesh.is_watertight else None,
        "triangles": int(len(mesh.faces)),
        "parts": parts,
        "checks": checks,
        "passed": all(c["ok"] for c in checks if c["blocking"]),
    }
    return report, mesh.export(file_type="stl")


def _positive_numbers(values, count, name):
    try:
        numbers = [float(v) for v in values]
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be numbers") from None
    if len(numbers) != count or not all(math.isfinite(n) and n > 0 for n in numbers):
        raise ValueError(f"{name} must be {count} positive numbers")
    return numbers


def build(request):
    bed = request.get("bed") or {}
    x, y, z = _positive_numbers([bed.get("x"), bed.get("y"), bed.get("z")], 3, "bed")
    expected = request.get("expected_size")
    if expected is not None:
        expected = _positive_numbers(expected, 3, "expected_size")
    part_count = request.get("part_count", 1)
    if not isinstance(part_count, int) or not 1 <= part_count <= 50:
        raise ValueError("part_count must be a whole number from 1 to 50")

    code = request.get("code")
    check_source(code)
    with _build_slot:
        raw, log = run_openscad(code)
        report, stl = inspect(raw, {"x": x, "y": y, "z": z, "round": bed.get("round") is True}, expected, part_count)
    return {"ok": True, "stl": base64.b64encode(stl).decode(), "report": report, "log": log}


class Handler(BaseHTTPRequestHandler):
    def _reply(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._reply(200, {"ok": True}) if self.path == "/health" else self._reply(404, {"ok": False})

    def do_POST(self):
        if self.path not in ("/build", "/printers", "/choices", "/defaults", "/slice"):
            return self._reply(404, {"ok": False, "error": "Not found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = 2 * MAX_STL_BYTES if self.path == "/slice" else MAX_REQUEST_BYTES
            if not 0 < length <= limit:
                return self._reply(413, {"ok": False, "error": "Request is empty or too large"})
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict):
                raise ValueError("Expected a JSON object")
            if self.path == "/build":
                return self._reply(200, build(request))
            if self.path == "/printers":
                return self._reply(200, slicer.printers())
            with _build_slot:
                if self.path == "/choices":
                    return self._reply(200, slicer.choices(request.get("printer")))
                if self.path == "/defaults":
                    return self._reply(200, slicer.defaults(request))
                code = slicer.slice_model(request["selection"], request["overrides"],
                                          base64.b64decode(request["stl"], validate=True))
            self.send_response(200)
            self.send_header("Content-Type", "text/x.gcode")
            self.send_header("Content-Length", str(len(code)))
            self.end_headers()
            self.wfile.write(code)
        except BuildError as e:
            self._reply(200, {"ok": False, "error": str(e)})
        except ValueError as e:
            self._reply(400, {"ok": False, "error": str(e)})
        except Exception as e:
            print(f"Build crashed: {e!r}")
            if self.path == "/build":
                return self._reply(200, {"ok": False, "error": "The model could not be checked."})
            self._reply(500, {"error": "Slicer failed. Check the worker log."})

    def log_message(self, format, *args):
        print(format % args)


if __name__ == "__main__":
    print(f"CAD worker listening on port {PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
