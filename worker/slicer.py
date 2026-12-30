"""Resolve compatible PrusaSlicer vendor presets and slice approved binary STLs."""

import configparser
import functools
import json
import math
import subprocess
import tempfile
from pathlib import Path

import trimesh

from slice_settings import BY_KEY, validate

VENDORS = ("Creality", "PrusaResearch", "Anycubic", "Elegoo", "Artillery", "Sovol", "Voron",
           "Ultimaker", "LulzBot", "BIQU", "FLSun", "Geeetech", "Snapmaker", "Anker")
RESOURCES = Path("/usr/share/PrusaSlicer/profiles")
MAX_GCODE = 64 * 1024 * 1024


def run(folder, *args, timeout=30):
    try:
        result = subprocess.run(
            ["prusa-slicer", *args], cwd=folder, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        raise ValueError("PrusaSlicer timed out. Try a simpler model or coarser layers.") from None
    # PrusaSlicer 2.9.2 returns 1 for successful JSON queries.
    if result.returncode == 1 and result.stdout.startswith("{") and any(
        arg.startswith("--query-") for arg in args
    ):
        return result.stdout
    if result.returncode:
        message = (result.stderr or result.stdout).strip()[-500:]
        raise ValueError(f"PrusaSlicer could not process this selection. {message}")
    return result.stdout


def install_presets(folder, vendors=VENDORS):
    vendor_dir = folder / "vendor"
    vendor_dir.mkdir()
    lines = []
    for vendor in vendors:
        bundle = RESOURCES / f"{vendor}.ini"
        if not bundle.exists():
            continue
        (vendor_dir / bundle.name).symlink_to(bundle)
        config = configparser.ConfigParser(interpolation=None, strict=False, allow_no_value=True)
        config.read(bundle, encoding="utf-8-sig")
        lines.append(f"[vendor:{vendor}]")
        for section in config.sections():
            if section.startswith("printer_model:") and config[section].get("technology", "FFF") == "FFF":
                variants = config[section].get("variants", "").replace(" ", "")
                lines.append(f"model:{section.split(':', 1)[1]} = {variants}")
    (folder / "PrusaSlicer.ini").write_text("\n".join(lines))


@functools.lru_cache(maxsize=1)
def printers():
    index = Path(__file__).with_name("printers.json")
    if index.exists():
        return json.loads(index.read_text())
    return discover_printers()


def discover_printers():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        install_presets(folder)
        models = json.loads(run(folder, "--datadir", tmp, "--query-printer-models"))
    catalog = {}
    for model in models["printer_models"]:
        for variant in model["variants"]:
            for profile in variant["printer_profiles"]:
                bed = profile["bed"]
                if profile["extruders_cnt"] != 1 or bed["type"] not in ("Rectangle", "Circle", "Circular"):
                    continue
                try:
                    nozzle = float(str(variant["name"]).removeprefix("HF"))
                except ValueError:
                    continue
                catalog[profile["name"]] = dict(model=model["name"], nozzle=nozzle,
                                                 bed=bed, vendor=model["vendor_id"])
    if not catalog:
        raise ValueError("No PrusaSlicer printer presets installed.")
    return catalog


@functools.lru_cache(maxsize=64)
def choices(printer):
    if printer not in printers():
        raise ValueError("Select a supported printer and nozzle.")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        install_presets(folder, [printers()[printer]["vendor"]])
        data = json.loads(run(folder, "--datadir", tmp, "--query-print-filament-profiles",
                              "--printer-profile", printer))
    profiles = {p["name"]: p["filament_profiles"] for p in data["print_profiles"]
                if p["filament_profiles"]}
    if not profiles:
        raise ValueError("No compatible filament presets for this printer.")
    return profiles


@functools.lru_cache(maxsize=128)
def preset(printer, quality, filament):
    if filament not in choices(printer).get(quality, []):
        raise ValueError("Select a compatible quality and filament.")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        install_presets(folder, [printers()[printer]["vendor"]])
        ini = folder / "preset.ini"
        run(folder, "--datadir", tmp, "--printer-profile", printer, "--print-profile", quality,
            "--material-profile", filament, "--save", str(ini))
        settings = dict(line.split(" = ", 1) for line in ini.read_text().splitlines()
                        if " = " in line and not line.startswith("#"))
    if (settings["printer_settings_id"] != printer or settings["print_settings_id"] != quality
            or settings["filament_settings_id"].strip('"') != filament):
        raise ValueError("The engine could not load all three presets. Choose another combination.")
    # Filament-specific retraction values take precedence over the printer's.
    # Resolve them once so the displayed values and later edits actually apply.
    for key in BY_KEY:
        override = "filament_" + key
        if (key.startswith("retract_") or key in ("wipe", "deretract_speed")) and settings.get(override, "nil") != "nil":
            settings[key] = settings[override]
            settings[override] = "nil"
    return settings


def configuration(selection):
    if not isinstance(selection, dict):
        raise ValueError("Choose your hardware and filament first.")
    printer, quality, filament = (selection.get(k) for k in ("printer", "quality", "filament"))
    if not all(isinstance(name, str) for name in (printer, quality, filament)):
        raise ValueError("Select a printer, quality and filament.")
    return preset(printer, quality, filament)


def defaults(selection):
    settings = configuration(selection)
    return {"settings": {k: settings[k] for k in BY_KEY if k in settings},
            "nozzle": float(settings["nozzle_diameter"]), "material": settings["filament_type"]}


def slice_model(selection, overrides, stl):
    settings = configuration(selection).copy()
    settings.update(validate(overrides, settings))
    settings.update(binary_gcode="0", post_process="", thumbnails="", complete_objects="0")
    points = [tuple(map(float, point.split("x"))) for point in settings["bed_shape"].split(",")]
    xs, ys = zip(*points)
    width, depth = max(xs) - min(xs), max(ys) - min(ys)
    center = f"{(min(xs) + max(xs)) / 2:g},{(min(ys) + max(ys)) / 2:g}"
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source = folder / "part.stl"
        source.write_bytes(stl)
        mesh = trimesh.load(source, file_type="stl")
        x, y, z = mesh.extents
        if x > width or y > depth:
            if y > width or x > depth:
                raise ValueError("The model exceeds the selected printer’s bed.")
            mesh.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [0, 0, 1]))
            mesh.export(source)
        if z > float(settings["max_print_height"]):
            raise ValueError("The model exceeds the selected printer’s height.")
        if len(points) > 4:
            footprint = mesh.vertices[:, :2] - mesh.bounds[:, :2].mean(axis=0)
            if (footprint ** 2).sum(axis=1).max() > (min(width, depth) / 2) ** 2:
                raise ValueError("The model exceeds the circular bed.")
        config = folder / "config.ini"
        config.write_text("".join(f"{key} = {value}\n" for key, value in settings.items()))
        output = folder / "part.gcode"
        run(folder, "--load", str(config), "--center", center, "--export-gcode",
            "--output", str(output), str(source), timeout=150)
        if not output.exists() or output.stat().st_size > MAX_GCODE:
            raise ValueError("No usable G-code produced. The limit is 64 MB.")
        code = output.read_bytes()
        if b";LAYER_CHANGE" not in code or b"\x00" in code:
            raise ValueError("The selected profile produced no printable layers.")
        return code
