import pytest
from octoprint_ai import scad

CODE = """\
// Phone stand
width = 80; // [40:150] Overall width in mm
wall_thickness=2.4;
angle = -15.5;  // [-30:0.5:0] Tilt
label = "a = 5;";
half = width / 2;
/*
hidden = 3;
*/
module base() {
  inner = 5; // not a setting
  cube([width, 10, wall_thickness]);
}
late = 7;
base();
"""


def test_reads_only_top_level_numbers():
    found = {p["name"]: p for p in scad.read_parameters(CODE)}
    assert list(found) == ["width", "wall_thickness", "angle", "late"]
    assert found["width"] == {
        "name": "width",
        "label": "Overall width in mm",
        "value": 80,
        "min": 40,
        "max": 150,
    }
    assert found["wall_thickness"]["label"] == "Wall thickness"
    assert (found["angle"]["value"], found["angle"]["min"], found["angle"]["max"]) == (-15.5, -30, 0)


def test_changes_only_what_was_asked():
    changed = scad.change_parameters(CODE, {"width": 95.5, "angle": "-10"})
    assert changed == CODE.replace("width = 80;", "width = 95.5;").replace("-15.5;", "-10;")


def test_whole_numbers_keep_their_zeros():
    assert "width = 100;" in scad.change_parameters(CODE, {"width": 100})
    assert "width = 0;" in scad.change_parameters(CODE, {"width": 0})


@pytest.mark.parametrize(
    "values",
    [None, {}, {"nope": 1}, {"inner": 1}, {"width": "1; import(x)"}, {"width": float("nan")}, {"width": True}, {"width": None}, {"width": 1e9}],
)
def test_bad_values_are_rejected(values):
    with pytest.raises(ValueError):
        scad.change_parameters(CODE, values)
