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
    assert profile["skipped"] == ["machine_start_gcode", "speed_infill"]
    assert validate(profile["overrides"], DEFAULTS) == {
        "fill_density": "12.0%", "layer_height": "0.24", "perimeters": "3",
        "support_material": "1", "support_material_threshold": "35", "support_material_buildplate_only": "1",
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
