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
        "step": 1,
        "group": "overall",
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
    "line,step",
    [
        ("holes = 4; // [2:8] Holes", 1),
        ("width = 80;", 1),
        ("angle = 10; // [0:0.5:30] Tilt", 0.5),
        ("width = 80.5; // [40:150] Width", 0.1),
        ("gap = 0.4; // [0.2:0.8] Gap", 0.01),
        ("wall = 2.4;", 0.1),
    ],
)
def test_slider_steps(line, step):
    assert scad.read_parameters(line)[0]["step"] == step


def test_parameter_groups_and_scale_preserve_exact_editable_source():
    source = "w = 4; // [1:8] {overall} Width (mm)\nhole_depth = 2;\ncube(w);\n"
    changed = scad.change_parameters(source, {"w": 4.123456})
    wrapped = scad.scaled_code(changed, 125.5)
    assert "scale([1.255, 1.255, 1.255])" in wrapped
    assert scad.unscaled_code(wrapped, 125.5) == changed
    width, hole = scad.read_parameters(changed)
    assert (width["label"], width["value"], width["group"]) == ("Width (mm)", 4.123456, "overall")
    assert hole["group"] == "fit"


@pytest.mark.parametrize("value", [0, 1001, float("nan"), True, None])
def test_invalid_scale_is_rejected(value):
    with pytest.raises(ValueError, match="Scale must be"):
        scad.scale_percent(value)


@pytest.mark.parametrize(
    "values",
    [None, {}, {"nope": 1}, {"inner": 1}, {"width": "1; import(x)"}, {"width": float("nan")}, {"width": True}, {"width": None}, {"width": 1e9}],
)
def test_bad_values_are_rejected(values):
    with pytest.raises(ValueError):
        scad.change_parameters(CODE, values)
