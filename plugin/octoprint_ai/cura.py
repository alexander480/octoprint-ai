"""Translate Cura's explicit changes after merging the machine and extruder stacks.

Only known process settings may reach PrusaSlicer. Never execute Cura expressions.
"""

import math
import re

from .slice_settings import BY_KEY, validate

# Specific controls take priority over parent controls, independent of file order.
DIRECT = {
    "layer_height": "layer_height", "layer_height_0": "first_layer_height",
    "line_width": "extrusion_width", "wall_line_width_0": "external_perimeter_extrusion_width",
    "wall_line_width_x": "perimeter_extrusion_width", "infill_line_width": "infill_extrusion_width",
    "support_line_width": "support_material_extrusion_width", "roofing_line_width": "top_infill_extrusion_width",
    "wall_line_count": "perimeters", "top_layers": "top_solid_layers", "bottom_layers": "bottom_solid_layers",
    "xy_offset": "xy_size_compensation", "print_thin_walls": "thin_walls",
    "ironing_enabled": "ironing", "ironing_line_spacing": "ironing_spacing", "speed_ironing": "ironing_speed",
    "infill_sparse_density": "fill_density", "infill_overlap": "infill_overlap",
    "infill_before_walls": "infill_first", "material_diameter": "filament_diameter",
    "material_print_temperature": "temperature", "material_print_temperature_layer_0": "first_layer_temperature",
    "material_bed_temperature": "bed_temperature", "material_bed_temperature_layer_0": "first_layer_bed_temperature",
    "speed_wall_x": "perimeter_speed", "speed_wall_0": "external_perimeter_speed",
    "speed_infill": "infill_speed", "speed_travel": "travel_speed", "speed_z_hop": "travel_speed_z",
    "speed_roofing": "top_solid_infill_speed", "speed_print_layer_0": "first_layer_speed",
    "speed_support_infill": "support_material_speed", "speed_support_interface": "support_material_interface_speed",
    "acceleration_print": "default_acceleration", "acceleration_travel": "travel_acceleration",
    "acceleration_wall_0": "external_perimeter_acceleration", "acceleration_wall_x": "perimeter_acceleration",
    "acceleration_infill": "infill_acceleration", "acceleration_print_layer_0": "first_layer_acceleration",
    "acceleration_topbottom": "solid_infill_acceleration",
    "retraction_amount": "retract_length", "retraction_retract_speed": "retract_speed",
    "retraction_prime_speed": "deretract_speed", "retraction_min_travel": "retract_before_travel",
    "retraction_hop": "retract_lift", "retract_at_layer_change": "retract_layer_change",
    "travel_avoid_other_parts": "avoid_crossing_perimeters",
    "cool_min_layer_time": "slowdown_below_layer_time", "cool_min_speed": "min_print_speed",
    "cool_min_layer_time_fan_speed_max": "fan_below_layer_time",
    "cool_fan_full_layer": "full_fan_speed_layer", "bridge_fan_speed": "bridge_fan_speed",
    "support_enable": "support_material", "support_top_distance": "support_material_contact_distance",
    "support_bottom_distance": "support_material_bottom_contact_distance",
    "support_xy_distance": "support_material_xy_spacing", "support_tree_angle": "support_tree_angle",
    "support_tree_angle_slow": "support_tree_angle_slow", "support_tree_branch_distance": "support_tree_branch_distance",
    "support_tree_branch_diameter": "support_tree_branch_diameter",
    "support_tree_branch_diameter_angle": "support_tree_branch_diameter_angle",
    "support_tree_tip_diameter": "support_tree_tip_diameter", "support_tree_top_rate": "support_tree_top_rate",
    "support_interface_layers": "support_material_interface_layers",
    "support_roof_layers": "support_material_interface_layers",
    "support_bottom_layers": "support_material_bottom_interface_layers",
    "skirt_line_count": "skirts", "skirt_gap": "skirt_distance", "skirt_height": "skirt_height",
    "brim_gap": "brim_separation", "brim_width": "brim_width", "raft_margin": "raft_expansion",
    "raft_airgap": "raft_contact_distance",
}

# A .curaprofile contains changes only. Use the matching Cura 5.2 Standard
# settings for this known combination, never infer material from a profile name.
# Sources: creality_base.def.json, base_global_standard.inst.cfg, fdmprinter.def.json.
ENDER_STANDARD = {
    "layer_height": "0.2", "layer_height_0": "0.2", "line_width": "0.4",
    "wall_line_count": "2", "top_bottom_thickness": "0.8", "infill_sparse_density": "20",
    "infill_pattern": "cubic", "infill_overlap": "30", "speed_print": "50", "speed_layer_0": "20",
    "speed_travel": "150", "adhesion_type": "skirt", "skirt_line_count": "3", "skirt_gap": "10",
    "support_enable": "False", "support_structure": "normal", "support_type": "everywhere",
    "support_interface_enable": "True", "support_interface_density": "33.333",
    "support_wall_count": "1", "cool_fan_enabled": "True", "cool_fan_speed": "100",
    "cool_fan_speed_0": "0", "cool_fan_full_layer": "4", "cool_min_speed": "10",
    "cool_min_layer_time": "10", "cool_min_layer_time_fan_speed_max": "10",
}


def matching_base(metadata, selection):
    return (metadata.get("definition") == "creality_base" and metadata.get("setting_version") == "20"
            and metadata.get("quality_type") == "standard"
            and selection.get("printer") == "Creality Ender-3 (0.4 mm nozzle)"
            and selection.get("filament") == "Generic PLA @CREALITY")


def literal(value):
    # Cura also serializes constants as "=True" or "=0.2".
    return value.strip().removeprefix("=").strip()


def number(value):
    value = literal(value).removesuffix("%").strip()
    if not re.fullmatch(r"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", value):
        raise ValueError
    result = float(value)
    if not math.isfinite(result):
        raise ValueError
    return result


def boolean(value):
    value = literal(value).lower()
    if value not in ("true", "false", "1", "0"):
        raise ValueError
    return value in ("true", "1")


class CuraImport:
    def __init__(self, changes, defaults, use_base, creality):
        self.defaults = defaults
        self.changes = changes
        self.values = (ENDER_STANDARD if use_base else {}) | changes
        self.use_base = use_base
        self.creality = creality
        self.settings = {}
        self.sources = {}
        self.notes = {}

    def put(self, source, target, value=None, note=""):
        if source not in self.values:
            return
        try:
            if value is None:
                value = literal(self.values[source])
            if callable(value):
                value = value(self.values[source])
            if isinstance(value, bool):
                value = int(value)
            elif BY_KEY[target]["min"] is None and not BY_KEY[target]["options"]:
                value = int(boolean(str(value)))
            elif isinstance(value, str) and BY_KEY[target]["unit"] == "%":
                value = value.removesuffix("%")
            validated = validate({target: value}, self.defaults, partial=True)
        except (ValueError, KeyError, OverflowError, ZeroDivisionError):
            self.notes[source] = "Unsupported value, formula or range"
            return
        self.settings.update(validated)
        self.sources[target] = source
        if note:
            self.notes[source] = note

    def get_number(self, key, fallback):
        try:
            value = number(self.values[key])
            if abs(value) > 100000:
                raise ValueError
            return value
        except (KeyError, ValueError):
            return fallback

    def flag(self, key):
        if key in self.values:
            try:
                return boolean(self.values[key])
            except ValueError:
                self.notes[key] = "Invalid switch or expression"
        return None

    def current(self, key, fallback=0):
        return float(self.settings.get(key, self.defaults.get(key, fallback)))

    def process(self):
        put = self.put
        for source, target in DIRECT.items():
            put(source, target)
        # Unlike PrusaSlicer, Cura derives first-layer temperatures from the regular ones.
        for source, target in [("material_print_temperature", "first_layer_temperature"),
                               ("material_bed_temperature", "first_layer_bed_temperature"),
                               ("retraction_speed", "retract_speed"), ("retraction_speed", "deretract_speed"),
                               ("speed_layer_0", "first_layer_speed"), ("speed_support", "support_material_speed"),
                               ("speed_wall", "perimeter_speed"), ("speed_wall", "external_perimeter_speed"),
                               ("speed_topbottom", "solid_infill_speed"), ("speed_topbottom", "top_solid_infill_speed"),
                               ("skin_line_width", "solid_infill_extrusion_width"),
                               ("skin_line_width", "top_infill_extrusion_width"),
                               ("wall_line_width", "perimeter_extrusion_width"),
                               ("wall_line_width", "external_perimeter_extrusion_width"),
                               ("support_z_distance", "support_material_contact_distance"),
                               ("support_z_distance", "support_material_bottom_contact_distance")]:
            if target not in self.settings:
                put(source, target)
        if "line_width" in self.values:
            for target in BY_KEY:
                if target.endswith("_extrusion_width") and target not in self.settings:
                    put("line_width", target)
        if "speed_print" in self.values:
            creality = self.creality
            for target, factor in [("perimeter", 0.5 if creality else 1), ("external_perimeter", 0.5),
                                   ("solid_infill", 0.5), ("top_solid_infill", 0.5), ("infill", 1),
                                   ("support_material", 0.5 if creality else 1)]:
                if target + "_speed" not in self.settings:
                    put("speed_print", target + "_speed", lambda x: number(x) * factor,
                        "Derived feature speeds")
        put("material_flow", "extrusion_multiplier", lambda x: number(x) / 100)
        put("inset_direction", "external_perimeters_first", lambda x: {"outside_in": 1, "inside_out": 0}[x])
        put("z_seam_type", "seam_position", lambda x: {"back": "rear", "shortest": "nearest",
                                                        "random": "random", "sharpest_corner": "aligned"}[x],
            "Closest seam placement")
        put("infill_pattern", "fill_pattern", lambda x: {
            "lines": "rectilinear", "zigzag": "rectilinear", "trihexagon": "stars",
            "cubicsubdiv": "adaptivecubic"}.get(x, x))
        for surface in ("top", "bottom"):
            put("top_bottom_pattern", surface + "_fill_pattern", lambda x: {
                "lines": "rectilinear", "zigzag": "rectilinear", "concentric": "concentric"}[x])
            source = surface + "_thickness" if surface + "_thickness" in self.values else "top_bottom_thickness"
            target = surface + "_solid_layers"
            if target not in self.settings:
                put(source, target, lambda x: math.ceil(round(number(x) / self.layer, 4)), "Converted to layers")
            if target in self.settings:
                put(self.sources[target], surface + "_solid_min_thickness", 0)
        if "wall_line_count" not in self.changes and "wall_thickness" in self.values:
            put("wall_thickness", "perimeters", lambda x: round(number(x) / self.width), "Converted to wall lines")
        if self.flag("retraction_enable") is False:
            put("retraction_enable", "retract_length", 0)
        elif self.flag("retraction_enable") and "retract_length" not in self.settings:
            put("retraction_enable", "retract_length", self.current("retract_length"))
        if self.flag("retraction_hop_enabled") is False:
            put("retraction_hop_enabled", "retract_lift", 0)
        if self.flag("acceleration_enabled") is False:
            for key in BY_KEY:
                if key.endswith("_acceleration"):
                    put("acceleration_enabled", key, 0)

    def adhesion(self):
        mode = self.values.get("adhesion_type")
        if mode not in ("brim", "skirt", "none", "raft"):
            return
        put = self.put
        if mode == "raft":
            count = 1
            for source, fallback in [("raft_interface_layers", 1), ("raft_surface_layers", 2)]:
                count += self.get_number(source, fallback)
                if source in self.values:
                    self.notes[source] = "Included in total raft layers"
            put("adhesion_type", "raft_layers", count)
        else:
            put("adhesion_type", "raft_layers", 0)
        if mode != "brim":
            put("adhesion_type", "brim_width", 0)
        elif "brim_width" not in self.settings:
            put("adhesion_type", "brim_width", 8)
        if mode != "skirt":
            put("adhesion_type", "skirts", 0)
        elif "skirts" not in self.settings:
            put("adhesion_type", "skirts", max(1, self.current("skirts")))
        if mode == "skirt":
            self.notes["adhesion_type"] = "Skirt enabled"

    def cooling(self):
        put = self.put
        enabled = self.flag("cool_fan_enabled")
        speeds = ("cool_fan_speed", "cool_fan_speed_min", "cool_fan_speed_max")
        parent, low, high = speeds
        if enabled is not None or any(key in self.values for key in speeds):
            for key, target in [(low, "min_fan_speed"), (high, "max_fan_speed")]:
                source = key if key in self.values else parent
                put(source, target, number)
            if enabled is None and not {"min_fan_speed", "max_fan_speed"}.intersection(self.settings):
                return
            if enabled is False:
                switch = "cool_fan_enabled"
                for target in ("min_fan_speed", "max_fan_speed", "bridge_fan_speed"):
                    put(switch, target, 0)
            else:
                switch = "cool_fan_enabled" if enabled else next(key for key in speeds if key in self.sources.values())
                if self.current("min_fan_speed") > self.current("max_fan_speed"):
                    if low not in self.changes:
                        put(high, "min_fan_speed", self.current("max_fan_speed"))
                    elif high not in self.changes:
                        put(low, "max_fan_speed", self.current("min_fan_speed"))
                if "bridge_fan_speed" not in self.settings:
                    put(switch, "bridge_fan_speed", self.current("max_fan_speed"))
            put(switch, "fan_always_on", self.current("min_fan_speed") > 0)
            put(switch, "cooling", self.current("max_fan_speed") > 0)
            put(switch, "enable_dynamic_fan_speeds", False)
        if "cool_fan_full_at_height" in self.changes and "cool_fan_full_layer" not in self.changes:
            first = self.defaults.get("first_layer_height", str(self.layer))
            first = self.get_number("layer_height_0", float(first[:-1]) * self.layer / 100
                                    if first.endswith("%") else float(first))
            put("cool_fan_full_at_height", "full_fan_speed_layer",
                lambda x: max(1, math.floor((number(x) - first) / self.layer + 1e-6) + 2),
                "Converted height to layer")
        if "cool_fan_speed_0" in self.values:
            initial = self.get_number("cool_fan_speed_0", -1)
            if 0 <= initial <= 100:
                note = "" if initial in (0, self.current("min_fan_speed")) else "Only on/off is available on layer one"
                put("cool_fan_speed_0", "disable_fan_first_layers", int(initial == 0), note)
        if self.current("full_fan_speed_layer") == 1 and "full_fan_speed_layer" in self.sources:
            put(self.sources["full_fan_speed_layer"], "disable_fan_first_layers", 0)


    def supports(self):
        put = self.put
        if self.flag("support_enable"):
            put("support_enable", "support_material_auto", True)
        put("support_structure", "support_material_style", lambda x: {"tree": "organic", "normal": "grid"}[x],
            "PrusaSlicer uses organic supports for trees" if self.values.get("support_structure") == "tree" else "")
        put("support_type", "support_material_buildplate_only",
            lambda x: {"buildplate": 1, "everywhere": 0}[x])
        put("support_angle", "support_material_threshold", lambda x: 90 - number(x) if number(x) < 90 else -1,
            "Measured from horizontal in PrusaSlicer")
        put("support_wall_count", "support_material_with_sheath", lambda x: {0: False, 1: True}[number(x)])
        put("support_pattern", "support_material_pattern", lambda x: {
            "lines": "rectilinear", "zigzag": "rectilinear", "grid": "rectilinear-grid"}[x],
            "Closest support pattern")
        if self.use_base:
            if "support_angle" not in self.values:
                put("support_enable", "support_material_threshold",
                    90 - math.floor(math.degrees(math.atan(self.width / (2 * self.layer)))))
            if "support_xy_distance" not in self.values:
                put("support_enable", "support_material_xy_spacing", self.width * 2)
            if "support_material_contact_distance" not in self.settings:
                gap = self.layer if self.layer >= 0.16 else 2 * self.layer
                tree = self.values["support_structure"] == "tree"
                put("support_enable", "support_material_contact_distance", round(gap + self.layer if tree else gap, 4))
                if tree and "support_material_bottom_contact_distance" not in self.settings:
                    put("support_enable", "support_material_bottom_contact_distance", gap)
            if "support_infill_rate" not in self.values and self.values["support_structure"] == "normal":
                self.values["support_infill_rate"] = "20"
        if "support_tree_angle" in self.values and "support_tree_angle_slow" not in self.values:
            if self.current("support_tree_angle_slow") > self.current("support_tree_angle"):
                put("support_tree_angle", "support_tree_angle_slow", self.current("support_tree_angle"))
        if "support_infill_angles" in self.values:
            put("support_infill_angles", "support_material_angle", lambda x: number(x.strip("[] ")))
        for side, target in (("roof", "support_material_interface_layers"),
                             ("bottom", "support_material_bottom_interface_layers")):
            switch = self.preferred("support_" + side + "_enable", "support_interface_enable")
            height = self.preferred("support_" + side + "_height", "support_interface_height")
            enabled = self.flag(switch)
            if enabled is False:
                put(switch, target, 0)
            elif target not in self.settings:
                if height in self.values:
                    put(height, target, lambda x: math.ceil(round(number(x) / self.layer, 4)), "Converted to layers")
                elif enabled:
                    put(switch, target, 4 if self.use_base else max(1, self.current("support_material_interface_layers")))
        pattern = self.preferred("support_roof_pattern", "support_interface_pattern", "support_bottom_pattern")
        put(pattern, "support_material_interface_pattern", lambda x: {
            "lines": "rectilinear", "zigzag": "rectilinear", "concentric": "concentric",
            "grid": "rectilinear"}[x], "One shared interface pattern")
        spacing = self.preferred("support_roof_line_distance", "support_interface_line_distance",
                                 "support_bottom_line_distance")
        density = self.preferred("support_roof_density", "support_interface_density", "support_bottom_density")
        width = self.get_number("support_line_width", self.width)
        for distance, rate, target, line in [
            ("support_line_distance", "support_infill_rate", "support_material_spacing", width),
            (spacing, density, "support_material_interface_spacing", self.get_number("support_interface_line_width", width)),
        ]:
            # Cura measures pitch between centers. PrusaSlicer asks for the clear gap.
            if distance in self.values:
                put(distance, target, lambda x: max(0, round(number(x) - line, 4)) if number(x) > 0 else -1,
                    "Converted line distance to gap")
            elif rate in self.values:
                put(rate, target, lambda x: round(line * (100 / number(x) - 1), 4),
                    "Estimated line gap from density")
        if "speed_support_interface" not in self.values:
            source = self.preferred("speed_support_roof", "speed_support_bottom")
            put(source, "support_material_interface_speed", note="One shared interface speed")

    def preferred(self, *keys):
        for values in (self.changes, self.values):
            for key in keys:
                if key in values:
                    return key
        return keys[0]

    def translate(self):
        self.layer = self.get_number("layer_height", self.current("layer_height", 0.2))
        if not 0.04 <= self.layer <= 0.8:
            self.layer = 0.2
        self.width = self.get_number("line_width", self.current("nozzle_diameter", 0.4))
        if not 0.15 <= self.width <= 1.5:
            self.width = 0.4
        self.process()
        self.adhesion()
        self.cooling()
        self.supports()
        report = []
        for key, value in self.values.items():
            targets = [target for target, origin in self.sources.items() if origin == key]
            if not targets and key not in self.changes:
                continue
            note = self.notes.get(key, "")
            if not targets and not note:
                note = "Overridden or inactive" if key in DIRECT else "No matching setting or superseded by a more specific value"
            report.append({"key": key, "value": value[:150] if "gcode" not in key else "(script excluded)",
                           "inherited": key not in self.changes, "targets": targets, "note": note})
        report.sort(key=lambda row: (row["inherited"], bool(row["targets"]), row["key"]))
        skipped = sorted(item["key"] for item in report if not item["targets"])
        return {"overrides": self.settings, "skipped": skipped, "cura": report}
