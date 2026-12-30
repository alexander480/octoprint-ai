"""Persist per-user slicing profiles and translate imported process settings."""

import configparser
import io
import json
import os
import threading
import uuid
import zipfile
import zlib

from .slice_settings import BY_KEY, validate
from .store import _read_json, _write_json, NotFound

MAX_IMPORT = 1024 * 1024
CURA = {
    "layer_height_0": "first_layer_height", "line_width": "extrusion_width",
    "wall_line_count": "perimeters", "top_layers": "top_solid_layers", "bottom_layers": "bottom_solid_layers",
    "infill_sparse_density": "fill_density", "infill_pattern": "fill_pattern",
    "infill_overlap": "infill_overlap", "material_print_temperature": "temperature",
    "material_print_temperature_layer_0": "first_layer_temperature",
    "material_bed_temperature": "bed_temperature", "material_bed_temperature_layer_0": "first_layer_bed_temperature",
    "material_flow": "extrusion_multiplier", "material_diameter": "filament_diameter",
    "speed_print": "perimeter_speed", "speed_wall": "perimeter_speed", "speed_wall_0": "external_perimeter_speed",
    "speed_infill": "infill_speed", "speed_layer_0": "first_layer_speed", "speed_travel": "travel_speed",
    "speed_support": "support_material_speed", "retraction_amount": "retract_length",
    "retraction_speed": "retract_speed", "retraction_min_travel": "retract_before_travel",
    "retraction_hop": "retract_lift", "support_enable": "support_material",
    "support_angle": "support_material_threshold", "support_z_distance": "support_material_contact_distance",
    "cool_fan_speed_min": "min_fan_speed", "cool_fan_speed_max": "max_fan_speed",
    "cool_min_layer_time": "slowdown_below_layer_time", "skirt_line_count": "skirts",
    "skirt_gap": "skirt_distance", "ironing_enabled": "ironing", "brim_gap": "brim_separation",
}
ORCA = {
    "initial_layer_print_height": "first_layer_height", "wall_loops": "perimeters",
    "top_shell_layers": "top_solid_layers", "bottom_shell_layers": "bottom_solid_layers",
    "sparse_infill_density": "fill_density", "sparse_infill_pattern": "fill_pattern",
    "outer_wall_speed": "external_perimeter_speed", "inner_wall_speed": "perimeter_speed",
    "sparse_infill_speed": "infill_speed", "initial_layer_speed": "first_layer_speed",
    "enable_support": "support_material", "support_on_build_plate_only": "support_material_buildplate_only",
    "support_top_z_distance": "support_material_contact_distance", "skirt_loops": "skirts",
    "line_width": "extrusion_width", "nozzle_temperature": "temperature",
    "nozzle_temperature_initial_layer": "first_layer_temperature",
    "hot_plate_temp": "bed_temperature", "hot_plate_temp_initial_layer": "first_layer_bed_temperature",
}


def _parse(raw):
    text = raw.decode("utf-8-sig").strip()
    if text.startswith("{"):
        data = json.loads(text)
        return data.get("name"), data, ORCA
    config = configparser.ConfigParser(interpolation=None, strict=False)
    if not text.startswith("["):
        text = "[process]\n" + text
    config.read_string(text)
    if config.has_section("values"):
        return config.get("general", "name", fallback=None), dict(config["values"]), CURA
    if len(config.sections()) != 1:
        raise ValueError("Export one profile at a time.")
    return None, dict(config[config.sections()[0]]), {}


def import_profile(raw, defaults):
    if len(raw) > MAX_IMPORT:
        raise ValueError("Import a profile smaller than 1 MB.")
    try:
        if raw.startswith(b"PK"):
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                files = [f for f in archive.infolist() if not f.is_dir() and not f.filename.startswith("__MACOSX")]
                if len(files) > 16 or sum(f.file_size for f in files) > MAX_IMPORT:
                    raise ValueError("Export a single Cura profile smaller than 1 MB.")
                sections = [_parse(archive.read(f)) for f in files]
        else:
            sections = [_parse(raw)]
    except (UnicodeError, configparser.Error, json.JSONDecodeError, zipfile.BadZipFile, RuntimeError,
            zlib.error, EOFError):
        raise ValueError("Choose a Cura profile, PrusaSlicer INI, or OrcaSlicer process JSON.") from None
    overrides = {}
    skipped = set()
    name = ""
    cura = {}
    for title, values, aliases in sections:
        if aliases is CURA:
            cura.update(values)
        if isinstance(title, str) and title:
            name = title[:80]
        for source, raw_value in values.items():
            if aliases is CURA and source in {"adhesion_type", "retraction_enable", "support_type"}:
                continue
            key = aliases.get(source, source)
            if key not in BY_KEY or key not in defaults:
                skipped.add(source)
                continue
            if isinstance(raw_value, list) and len(raw_value) == 1:
                raw_value = raw_value[0]
            value = str(raw_value).strip()
            try:
                if source == "material_flow":
                    value = str(float(value) / 100)
                if source == "support_angle":
                    value = str(90 - float(value))
                if key == "fill_pattern":
                    value = {"lines": "rectilinear", "trihexagon": "stars"}.get(value, value)
                if value.lower() in ("true", "false"):
                    value = "1" if value.lower() == "true" else "0"
                overrides.update(validate({key: value}, defaults, partial=True))
            except ValueError:
                skipped.add(source)
    # Cura splits settings across printer and extruder files. Resolve switches last.
    if "adhesion_type" in cura:
        adhesion = cura["adhesion_type"]
        if adhesion in ("brim", "skirt", "none"):
            overrides["raft_layers"] = "0"
            if adhesion != "brim":
                overrides["brim_width"] = "0"
            elif "brim_width" not in overrides:
                overrides["brim_width"] = "8"
            if adhesion != "skirt":
                overrides["skirts"] = "0"
            else:
                overrides.setdefault("skirts", "1")
        else:
            skipped.add("adhesion_type")
    if "retraction_enable" in cura:
        if cura["retraction_enable"].lower() == "false":
            overrides["retract_length"] = "0"
        elif cura["retraction_enable"].lower() != "true":
            skipped.add("retraction_enable")
    if "support_type" in cura:
        if cura["support_type"] in ("buildplate", "everywhere"):
            overrides["support_material_buildplate_only"] = "1" if cura["support_type"] == "buildplate" else "0"
        else:
            skipped.add("support_type")
    if not overrides:
        raise ValueError("No compatible settings found. Export a single process profile with explicit values.")
    return {"name": name, "overrides": overrides, "skipped": sorted(skipped)}


class Profiles:
    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.Lock()
        os.makedirs(folder, exist_ok=True)

    def _all(self):
        if not os.path.exists(os.path.join(self.folder, "slicer.json")):
            return {}
        return _read_json(self.folder, "slicer.json")

    def list(self, user):
        with self.lock:
            return list(self._all().get(user, {}).values())

    def save(self, user, identifier, name, selection, overrides):
        with self.lock:
            data = self._all()
            profiles = data.setdefault(user, {})
            if identifier and identifier not in profiles:
                raise NotFound("That profile is no longer available.")
            identifier = identifier or uuid.uuid4().hex
            profiles[identifier] = dict(id=identifier, name=name, selection=selection, overrides=overrides)
            _write_json(self.folder, "slicer.json", data)
            return profiles[identifier]

    def delete(self, user, identifier):
        with self.lock:
            data = self._all()
            if not data.get(user, {}).pop(identifier, None):
                raise NotFound("That profile is no longer available.")
            _write_json(self.folder, "slicer.json", data)
