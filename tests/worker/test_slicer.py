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


def test_filament_specific_retraction_is_resolved():
    selected = dict(printer="FLSun QQS Pro", quality="0.20mm QUALITY @FLSUN", filament="Generic PLA @FLSUN")
    preset = slicer.configuration(selected)
    assert preset["retract_length"] == "3"
    assert preset["filament_retract_length"] == "nil"
    with pytest.raises(ValueError, match="circular bed"):
        slicer.slice_model(selected, {}, cube((235, 235, 10)))
