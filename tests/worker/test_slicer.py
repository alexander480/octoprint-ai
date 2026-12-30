"""Exercise packaged PrusaSlicer and vendor presets, without a printer."""

import sys

import pytest
import trimesh

sys.path.insert(0, "/app")
import slicer  # noqa: E402

ENDER = dict(printer="Creality Ender-3 (0.4 mm nozzle)", quality="0.20 mm NORMAL (0.4 mm nozzle) @CREALITY",
             filament="Generic PLA @CREALITY")
PRUSA = dict(printer="Original Prusa i3 MK3S & MK3S+", quality="0.20mm QUALITY @MK3", filament="Generic PLA")


def cube(size=(10, 10, 10)):
    return trimesh.creation.box(size).export(file_type="stl")


@pytest.mark.parametrize("selection,temperature", [(ENDER, "205"), (PRUSA, "210")])
def test_compatible_preset_to_plain_gcode(selection, temperature):
    assert slicer.printers()[selection["printer"]]["nozzle"] == 0.4
    settings = slicer.defaults(selection)["settings"]
    assert settings["temperature"] == temperature
    assert settings["layer_height"] == "0.2"
    assert settings["bed_temperature"] == "60"
    assert "start_gcode" not in settings
    gcode = slicer.slice_model(selection, {"fill_density": "23%", "perimeters": "2"}, cube())
    assert b";LAYER_CHANGE" in gcode and b"G1 X" in gcode
    assert b"; fill_density = 23%" in gcode
    assert b"; perimeters = 2" in gcode
    assert b"; estimated printing time" in gcode
    assert b"\0" not in gcode
    assert slicer.defaults(selection)["settings"] == settings


def test_unsupported_selections_are_not_replaced_by_fallbacks():
    with pytest.raises(ValueError, match="supported printer"):
        slicer.choices("unknown")
    with pytest.raises(ValueError, match="compatible"):
        slicer.defaults(ENDER | {"filament": "unknown"})


@pytest.mark.parametrize("size", [(230, 10, 10), (10, 10, 260)])
def test_oversize_models_are_rejected(size):
    with pytest.raises(ValueError, match="exceeds"):
        slicer.slice_model(ENDER, {}, cube(size))


def test_worker_checks_overrides_independently():
    with pytest.raises(ValueError, match="Unsupported"):
        slicer.slice_model(ENDER, {"start_gcode": "ignored"}, cube())


def test_supports_and_fan_commands_follow_the_import_controls():
    stem = trimesh.creation.box([8, 8, 12])
    cap = trimesh.creation.box([40, 8, 3])
    cap.apply_translation([0, 0, 7.5])
    overhang = trimesh.util.concatenate([stem, cap]).export(file_type="stl")
    settings = dict(support_material="1", support_material_style="organic",
                    support_material_buildplate_only="0", cooling="1", fan_always_on="1",
                    min_fan_speed="100", max_fan_speed="100", disable_fan_first_layers="1",
                    full_fan_speed_layer="4", first_layer_temperature="220", first_layer_bed_temperature="65")
    code = slicer.slice_model(ENDER, settings, overhang)
    assert b";TYPE:Support material" in code
    assert b"M109 S220" in code and b"M190 S65" in code
    layers = code.split(b";LAYER_CHANGE")
    # PrusaSlicer writes each fan command immediately before the new layer marker.
    assert layers[0].rstrip().endswith(b"M107")
    assert layers[1].rstrip().endswith(b"M106 S84.15")
    assert layers[2].rstrip().endswith(b"M106 S170.85")
    assert layers[3].rstrip().endswith(b"M106 S255")
    settings.update(support_material="0", cooling="0", fan_always_on="0", min_fan_speed="0",
                    max_fan_speed="0", bridge_fan_speed="0", enable_dynamic_fan_speeds="0")
    off = slicer.slice_model(ENDER, settings, overhang)
    assert b";TYPE:Support material" not in off
    assert b"\nM106 S" not in off


def test_filament_specific_retraction_is_resolved():
    selected = dict(printer="FLSun QQS Pro", quality="0.20mm QUALITY @FLSUN", filament="Generic PLA @FLSUN")
    preset = slicer.configuration(selected)
    assert preset["retract_length"] == "3"
    assert preset["filament_retract_length"] == "nil"
    with pytest.raises(ValueError, match="circular bed"):
        slicer.slice_model(selected, {}, cube((235, 235, 10)))
