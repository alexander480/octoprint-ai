import io
import zipfile

import pytest
from octoprint_ai.profiles import Profiles, import_profile, MAX_IMPORT
from octoprint_ai.slice_settings import BY_KEY, validate
from octoprint_ai.store import NotFound

DEFAULTS = dict.fromkeys(BY_KEY, "0") | dict(
    nozzle_diameter="0.4", first_layer_height="0.2", layer_height="0.2",
    min_fan_speed="10", max_fan_speed="100",
)


def test_cura_archive_merges_machine_and_extruder_and_excludes_scripts():
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("global.cfg", """[general]
name = Draft
[values]
layer_height = 0.24
adhesion_type = brim
support_enable = True
support_type = buildplate
support_angle = 55
machine_start_gcode = ignored
""")
        archive.writestr("extruder.cfg", """[values]
infill_sparse_density = 12
wall_line_count = 3
material_flow = 98
brim_width = 5
retraction_enable = False
retraction_amount = 4
speed_infill = =speed_print
""")
    profile = import_profile(raw.getvalue(), DEFAULTS)
    assert profile["name"] == "Draft"
    assert profile["skipped"] == ["machine_start_gcode", "retraction_amount", "speed_infill"]
    assert validate(profile["overrides"], DEFAULTS) == {
        "fill_density": "12.0%", "layer_height": "0.24", "perimeters": "3",
        "support_material": "1", "support_material_threshold": "35", "support_material_buildplate_only": "1",
        "support_material_auto": "1",
        "brim_width": "5.0", "raft_layers": "0", "skirts": "0", "extrusion_multiplier": "0.98",
        "retract_length": "0.0",
    }


def test_prusa_ini():
    result = import_profile(b"# preset\nfill_density = 25%\nfirst_layer_height = 110%\npost_process = x", DEFAULTS)
    assert result["overrides"] == {"fill_density": "25.0%", "first_layer_height": "110.0%"}
    assert result["skipped"] == ["post_process"]


def test_orca_json():
    result = import_profile(b'{"name":"Fine","wall_loops":"4","enable_support":true,'
                            b'"nozzle_temperature":["210"],"sparse_infill_pattern":"gyroid"}', DEFAULTS)
    assert result["overrides"] == dict(perimeters="4", support_material="1", temperature="210",
                                       fill_pattern="gyroid")


@pytest.mark.parametrize("raw", [b"wrong", b"PKbroken", b'{"temperature":999}', b"x" * (MAX_IMPORT + 1)])
def test_invalid_or_unsupported_import(raw):
    with pytest.raises(ValueError):
        import_profile(raw, DEFAULTS)


@pytest.mark.parametrize("changes", [
    {"perimeters": 2.5}, {"layer_height": "0.35"}, {"first_layer_height": "200%"},
    {"bed_temperature": 150}, {"max_fan_speed": "5"}, {"fill_density": "105%"},
    {"fill_density": "nan"}, {"support_material": "2"}, {"fill_pattern": "unknown"},
    {"start_gcode": "ignored"}, {"nozzle_diameter": 1}, {"temperature": "210\npost_process = x"},
])
def test_invalid_edits(changes):
    with pytest.raises(ValueError):
        validate(changes, DEFAULTS)


def test_saved_profiles_are_private_editable_and_persistent(tmp_path):
    first = Profiles(tmp_path)
    selection = dict(printer="printer", quality="quality", filament="filament")
    saved = first.save("owner", "", "Fine", selection, {})
    second = Profiles(tmp_path)
    assert second.list("owner") == [saved]
    assert second.list("other") == []
    with pytest.raises(NotFound):
        second.save("other", saved["id"], "Changed", selection, {})
    with pytest.raises(NotFound):
        second.delete("other", saved["id"])
    updated = second.save("owner", saved["id"], "Strong", selection, {"perimeters": "4"})
    assert first.list("owner") == [updated]
    first.delete("owner", saved["id"])
    assert first.list("owner") == []


ENDER = {"printer": "Creality Ender-3 (0.4 mm nozzle)", "filament": "Generic PLA @CREALITY"}


def cura(global_settings="", extruder_settings="", selection=None):
    raw = io.BytesIO()
    header = """[general]
name = Example
definition = creality_base
[metadata]
type = quality_changes
quality_type = standard
setting_version = 20
"""
    with zipfile.ZipFile(raw, "w") as archive:
        # Cura can export the tool first. Its settings must still win.
        archive.writestr("tool", header + "position = 0\n[values]\n" + extruder_settings)
        archive.writestr("global", header + "[values]\n" + global_settings)
    result = import_profile(raw.getvalue(), DEFAULTS, selection)
    validate(result["overrides"], DEFAULTS)
    return result


def test_sparse_standard_profile_separates_file_values_from_base(tmp_path):
    result = cura("adhesion_type = skirt\nmaterial_bed_temperature = 65",
                  "material_print_temperature = 220.0", ENDER)
    assert not result["skipped"]
    rows = result["cura"]
    assert {r["key"] for r in rows if not r["inherited"]} == {
        "adhesion_type", "material_bed_temperature", "material_print_temperature"}
    settings = result["overrides"]
    assert settings["first_layer_temperature"] == settings["temperature"] == "220"
    assert settings["first_layer_bed_temperature"] == settings["bed_temperature"] == "65"
    assert settings["skirts"] == "3" and float(settings["skirt_distance"]) == 10
    assert settings["support_material"] == "0"
    assert settings["min_fan_speed"] == settings["max_fan_speed"] == "100"
    assert settings["disable_fan_first_layers"] == "1"
    assert settings["full_fan_speed_layer"] == "4"
    Profiles(tmp_path).save("u", "", "profile", ENDER, settings, rows)
    assert Profiles(tmp_path).list("u")[0]["cura"] == rows


def test_base_does_not_leak_to_other_filaments_or_printers():
    for key in ENDER:
        result = cura("material_print_temperature = 220", "material_print_temperature_layer_0 = 225",
                      ENDER | {key: "other"})
        assert result["overrides"] == {"temperature": "220", "first_layer_temperature": "225"}
        assert all(not row["inherited"] for row in result["cura"])


def test_tree_support_everywhere_and_fan():
    result = cura("support_enable = True\nsupport_structure = tree\nsupport_type = everywhere",
                  "cool_fan_enabled = True\ncool_fan_speed = 80\ncool_fan_speed_0 = 0\ncool_fan_full_layer = 4",
                  ENDER)
    assert not result["skipped"]
    settings = result["overrides"]
    assert settings["support_material"] == settings["support_material_auto"] == "1"
    assert settings["support_material_style"] == "organic"
    assert settings["support_material_buildplate_only"] == "0"
    assert settings["support_material_contact_distance"] == "0.4"
    assert settings["support_material_bottom_contact_distance"] == "0.2"
    assert settings["min_fan_speed"] == settings["max_fan_speed"] == settings["bridge_fan_speed"] == "80"
    assert settings["cooling"] == settings["fan_always_on"] == "1"


@pytest.mark.parametrize("fan", ["cool_fan_speed = 0", "cool_fan_enabled = False\ncool_fan_speed = 100"])
def test_disable_fan_overrides_printer_bridge_and_dynamic_speeds(fan):
    settings = cura("", fan)["overrides"]
    for key in ("min_fan_speed", "max_fan_speed", "fan_always_on", "bridge_fan_speed",
                "enable_dynamic_fan_speeds", "cooling"):
        assert settings[key] == "0"


def test_fan_precedence_and_height():
    settings = cura("cool_fan_speed = 90\ncool_fan_speed_max = 95\nlayer_height = 0.2",
                    "cool_fan_speed_min = 25%\ncool_fan_speed = 70\ncool_fan_full_at_height = 0.6\n"
                    "cool_min_layer_time_fan_speed_max = 15\ncool_min_speed = 7")["overrides"]
    assert settings["min_fan_speed"] == "25"
    assert settings["max_fan_speed"] == "95"
    assert settings["full_fan_speed_layer"] == "4"
    assert settings["fan_below_layer_time"] == "15"
    assert float(settings["min_print_speed"]) == 7


def test_convert_support_geometry_and_separate_interfaces():
    result = cura("""support_enable = true
support_type = buildplate
support_structure = normal
support_pattern = lines
support_z_distance = 0.25
support_xy_distance = 0.8
support_interface_enable = True
support_infill_rate = 20
support_line_width = 0.4
""", """support_top_distance = 0.2
support_roof_height = 0.6
support_bottom_enable = False
support_interface_density = 80
""")
    s = result["overrides"]
    assert s["support_material_interface_layers"] == "3"
    assert s["support_material_bottom_interface_layers"] == "0"
    assert s["support_material_contact_distance"] == "0.2"
    assert s["support_material_bottom_contact_distance"] == "0.25"
    assert s["support_material_xy_spacing"] == "0.8"
    assert s["support_material_spacing"] == "1.6"
    assert s["support_material_interface_spacing"] == "0.1"


def test_unsupported_formula_and_script_do_not_reach_engine():
    result = cura("support_enable = =True\nsupport_structure = unknown\ncool_fan_speed = =some_function()"
                  "\nmachine_start_gcode = should never reach the worker")
    assert result["skipped"] == ["cool_fan_speed", "machine_start_gcode", "support_structure"]
    assert result["overrides"] == {"support_material": "1", "support_material_auto": "1"}
    assert "should never" not in str(result)


def test_multi_extruder_import_is_rejected_instead_of_overwriting_tool_zero():
    with pytest.raises(ValueError, match="single-extruder"):
        import_profile(b"[metadata]\nposition = 1\n[values]\ncool_fan_speed = 0", DEFAULTS)
