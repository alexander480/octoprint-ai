"""The same editable, typed settings drive the OctoPrint UI and the slicer CLI."""

import re

FIELDS = []


def field(key, label, unit="", low=None, high=None, *, options=None, quick=False, integer=False):
    FIELDS.append(dict(key=key, label=label, unit=unit, min=low, max=high, group=group,
                       options=options, quick=quick, integer=integer))


group = "Quality"
field("layer_height", "Layer height", "mm", 0.04, 0.8, quick=True)
field("first_layer_height", "First layer height", "mm", 0.04, 0.8)
field("extrusion_width", "Line width", "mm", 0.15, 1.5)
field("elefant_foot_compensation", "Elephant foot compensation", "mm", 0, 1)
field("xy_size_compensation", "Horizontal expansion", "mm", -2, 2)
field("resolution", "Path resolution", "mm", 0, 1)

group = "Walls and surfaces"
field("perimeters", "Wall lines", "", 1, 20, integer=True, quick=True)
field("top_solid_layers", "Top layers", "", 0, 40, integer=True)
field("bottom_solid_layers", "Bottom layers", "", 0, 40, integer=True)
field("seam_position", "Seam position", options=["aligned", "nearest", "random", "rear"])
field("perimeter_generator", "Wall generator", options=["arachne", "classic"])
field("external_perimeters_first", "Outer wall first")
field("ironing", "Iron top surfaces")
field("ironing_spacing", "Ironing line spacing", "mm", 0.05, 1)
field("ironing_speed", "Ironing speed", "mm/s", 1, 100)

group = "Infill"
field("fill_density", "Infill density", "%", 0, 100, quick=True)
field("fill_pattern", "Infill pattern", options=["grid", "gyroid", "rectilinear", "cubic",
      "honeycomb", "triangles", "concentric", "adaptivecubic", "stars", "line", "supportcubic"], quick=True)
field("fill_angle", "Infill angle", "°", 0, 360)
field("infill_every_layers", "Combine every N layers", "", 1, 10, integer=True)
field("infill_first", "Print infill first")
field("infill_overlap", "Infill overlap", "%", 0, 100)

group = "Material"
for key, label in [("temperature", "Nozzle"), ("first_layer_temperature", "First layer nozzle"),
                   ("bed_temperature", "Bed"), ("first_layer_bed_temperature", "First layer bed")]:
    bed = "bed" in key
    field(key, label, "°C", 0 if bed else 160, 110 if bed else 260,
          integer=True, quick=not key.startswith("first"))
field("filament_diameter", "Filament diameter", "mm", 1.5, 3)
field("extrusion_multiplier", "Flow multiplier", "×", 0.5, 1.5)
field("filament_max_volumetric_speed", "Maximum flow", "mm³/s", 1, 40)

group = "Speed"
for key, label in [("perimeter", "Walls"), ("external_perimeter", "Outer walls"),
                   ("infill", "Infill"), ("solid_infill", "Solid infill"), ("top_solid_infill", "Top surface"),
                   ("first_layer", "First layer"), ("bridge", "Bridges"), ("travel", "Travel"),
                   ("support_material", "Supports")]:
    field(key + "_speed", label, "mm/s", 1, 350, quick=key == "perimeter")
field("default_acceleration", "Acceleration (0 uses firmware)", "mm/s²", 0, 5000, integer=True)

group = "Travel"
field("retract_length", "Retraction", "mm", 0, 12)
field("retract_speed", "Retract speed", "mm/s", 1, 100)
field("retract_before_travel", "Minimum travel for retraction", "mm", 0, 50)
field("retract_lift", "Z hop", "mm", 0, 5)
field("retract_layer_change", "Retract on layer change")
field("wipe", "Wipe while retracting")
field("avoid_crossing_perimeters", "Avoid crossing walls")

group = "Cooling"
field("cooling", "Automatic cooling")
field("fan_always_on", "Keep fan on after first layers")
field("disable_fan_first_layers", "Initial layers without fan", "", 0, 50, integer=True)
field("min_fan_speed", "Minimum fan", "%", 0, 100, integer=True)
field("max_fan_speed", "Maximum fan", "%", 0, 100, integer=True)
field("bridge_fan_speed", "Bridge fan", "%", 0, 100, integer=True)
field("slowdown_below_layer_time", "Slow down below", "s", 0, 120, integer=True)
field("min_print_speed", "Minimum print speed", "mm/s", 1, 100)

group = "Support"
field("support_material", "Generate supports", quick=True)
field("support_material_buildplate_only", "From build plate only")
field("support_material_style", "Support style", options=["grid", "snug", "organic"])
field("support_material_threshold", "Overhang angle from horizontal (0 auto)", "°", 0, 90, integer=True)
field("support_material_spacing", "Support spacing", "mm", 0.2, 15)
field("support_material_contact_distance", "Contact gap", "mm", 0, 1)
field("support_material_interface_layers", "Interface layers", "", 0, 15, integer=True)

group = "Build plate adhesion"
field("brim_width", "Brim width (0 off)", "mm", 0, 30, quick=True)
field("brim_separation", "Brim gap", "mm", 0, 2)
field("skirts", "Skirt loops", "", 0, 20, integer=True)
field("skirt_distance", "Skirt distance", "mm", 0, 30)
field("skirt_height", "Skirt layers", "", 1, 20, integer=True)
field("raft_layers", "Raft layers", "", 0, 10, integer=True)

BY_KEY = {spec["key"]: spec for spec in FIELDS}


def validate_value(spec, value):
    if spec["options"]:
        valid = value in spec["options"]
    elif spec["min"] is None:
        valid = isinstance(value, bool)
    else:
        valid = (type(value) in (float, int) and spec["min"] <= value <= spec["max"]
                 and (not spec["integer"] or int(value) == value))
    if not valid:
        raise ValueError(f"Check the value for {spec['label']}.")
    return int(value) if spec["integer"] else value


PERCENT = {"fill_density", "infill_overlap"}
RELATIVE = {"first_layer_height", "first_layer_speed", "external_perimeter_speed", "solid_infill_speed",
            "top_solid_infill_speed", "extrusion_width"}


def validate(overrides, defaults, partial=False):
    if not isinstance(overrides, dict) or not overrides.keys() <= BY_KEY.keys():
        raise ValueError("Unsupported slicer settings.")
    result = {}
    for key, raw in overrides.items():
        spec = BY_KEY[key]
        value = str(raw)
        if key not in defaults:
            raise ValueError("This setting is unavailable for your printer.")
        if spec["options"]:
            result[key] = validate_value(spec, value)
        elif spec["min"] is None:
            if value not in ("0", "1"):
                raise ValueError(f"Check {spec['label']}.")
            result[key] = value
        else:
            relative = value.endswith("%") and key in RELATIVE
            if value.endswith("%") and (relative or key in PERCENT):
                value = value[:-1]
            if not re.fullmatch(r"-?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)", value):
                raise ValueError(f"Check the number for {spec['label']}.")
            number = float(value)
            if relative:
                if not 0 < number <= 300:
                    raise ValueError(f"Check the percentage for {spec['label']}.")
            else:
                number = validate_value(spec, number)
            result[key] = str(number) + ("%" if relative or key in PERCENT else "")
    if partial:
        return result
    settings = defaults | result
    nozzle = float(settings["nozzle_diameter"])
    height = float(settings["layer_height"])
    first = settings["first_layer_height"]
    first_height = float(first[:-1]) * height / 100 if first.endswith("%") else float(first)
    if max(height, first_height) > 0.8 * nozzle + 1e-6:
        raise ValueError("Layer height must be at most 80% of nozzle diameter.")
    if float(settings["min_fan_speed"]) > float(settings["max_fan_speed"]):
        raise ValueError("Minimum fan speed exceeds maximum fan speed.")
    return result
