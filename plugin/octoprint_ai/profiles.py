"""Persist per-user slicing profiles and translate imported process settings."""

import configparser
import io
import json
import os
import threading
import uuid
import zipfile
import zlib

from .cura import CuraImport, matching_base
from .slice_settings import BY_KEY, validate
from .store import _read_json, _write_json, NotFound

MAX_IMPORT = 1024 * 1024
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
        return data.get("name"), data, ORCA, None
    config = configparser.ConfigParser(interpolation=None, strict=False)
    if not text.startswith("["):
        text = "[process]\n" + text
    config.read_string(text)
    if config.has_section("values"):
        info = {k: config.get("metadata", k, fallback="") for k in ("position", "quality_type", "setting_version")}
        info["definition"] = config.get("general", "definition", fallback="")
        return config.get("general", "name", fallback=None), dict(config["values"]), {}, info
    if len(config.sections()) != 1:
        raise ValueError("Export one profile at a time.")
    return None, dict(config[config.sections()[0]]), {}, None


def import_profile(raw, defaults, selection=None):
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
    if any(info is not None for _, _, _, info in sections):
        if not all(info is not None and info["position"] in ("", "0") for _, _, _, info in sections):
            raise ValueError("Choose a single-extruder Cura profile.")
        # The extruder overrides the machine irrespective of ZIP member order.
        sections.sort(key=lambda section: bool(section[3]["position"]))
        changes = {}
        name = ""
        for title, values, _, info in sections:
            name = name or (title or "")[:80]
            changes.update(values)
        if len(changes) > 1400 or any(len(key) > 160 for key in changes):
            raise ValueError("Choose one Cura print profile.")
        metadata = sections[0][3]
        result = CuraImport(changes, defaults, matching_base(metadata, selection or {}),
                            metadata["definition"].startswith("creality")).translate()
        if not result["overrides"]:
            raise ValueError("No applicable Cura settings. Check the exported profile for explicit process values.")
        return {"name": name, **result}

    overrides = {}
    skipped = set()
    name = ""
    for title, values, aliases, _ in sections:
        if isinstance(title, str) and title:
            name = title[:80]
        for source, raw_value in values.items():
            key = aliases.get(source, source)
            if key not in BY_KEY or key not in defaults:
                skipped.add(source)
                continue
            if isinstance(raw_value, list) and len(raw_value) == 1:
                raw_value = raw_value[0]
            value = str(raw_value).strip()
            try:
                if key == "fill_pattern":
                    value = {"lines": "rectilinear", "trihexagon": "stars"}.get(value, value)
                if value.lower() in ("true", "false"):
                    value = "1" if value.lower() == "true" else "0"
                overrides.update(validate({key: value}, defaults, partial=True))
            except ValueError:
                skipped.add(source)
    if not overrides:
        raise ValueError("No compatible settings found. Export a single process profile with explicit values.")
    return {"name": name, "overrides": overrides, "skipped": sorted(skipped)}


def checked_report(rows):
    """Bound display-only metadata. The worker receives validated overrides only."""
    if not isinstance(rows, list) or len(rows) > 1500:
        raise ValueError("Invalid import report.")
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"key", "value", "inherited", "targets", "note"}
                or not all(isinstance(row[k], str) and len(row[k]) <= 160 for k in ("key", "value", "note"))
                or not isinstance(row["inherited"], bool) or not isinstance(row["targets"], list)
                or len(row["targets"]) > len(BY_KEY)
                or any(not isinstance(k, str) or k not in BY_KEY for k in row["targets"])):
            raise ValueError("Invalid import entry.")
    return rows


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

    def save(self, user, identifier, name, selection, overrides, cura=None):
        with self.lock:
            data = self._all()
            profiles = data.setdefault(user, {})
            if identifier and identifier not in profiles:
                raise NotFound("That profile is no longer available.")
            identifier = identifier or uuid.uuid4().hex
            profiles[identifier] = dict(id=identifier, name=name, selection=selection, overrides=overrides)
            if cura:
                profiles[identifier]["cura"] = checked_report(cura)
            _write_json(self.folder, "slicer.json", data)
            return profiles[identifier]

    def delete(self, user, identifier):
        with self.lock:
            data = self._all()
            if not data.get(user, {}).pop(identifier, None):
                raise NotFound("That profile is no longer available.")
            _write_json(self.folder, "slicer.json", data)
