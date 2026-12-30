"""Runs the real OpenSCAD and mesh checks: docker compose run --rm worker-tests"""

import base64
import sys

import pytest

sys.path.insert(0, "/app")
import worker  # noqa: E402

BED = {"x": 200, "y": 200, "z": 200}


def build(code, **extra):
    return worker.build({"code": code, "bed": BED, **extra})


def check(result, key):
    return next(c for c in result["report"]["checks"] if c["key"] == key)


def test_box_is_built_to_size_and_passes():
    result = build("translate([-20,-30,0]) cube([40,60,10]);", expected_size=[40, 60, 10])
    assert result["report"]["passed"]
    assert result["report"]["size_mm"] == [40, 60, 10]
    assert result["report"]["volume_cm3"] == pytest.approx(24)
    assert check(result, "size")["ok"]
    assert len(base64.b64decode(result["stl"])) == 84 + 50 * result["report"]["triangles"]


def test_scaled_source_keeps_parameters_and_produces_the_expected_stl():
    result = build(
        "module aip_unscaled_model() { width=8; module part() { cube(width); } part(); }"
        "scale([1.25,1.25,1.25]) aip_unscaled_model();"
    )
    assert result["report"]["passed"]
    assert result["report"]["size_mm"] == [10, 10, 10]


def test_loose_part_fails():
    result = build("cube(10); translate([50,0,0]) cube(10);")
    assert not result["report"]["passed"]
    assert not check(result, "parts")["ok"]


def test_several_parts_are_fine_when_asked_for():
    assert build("cube(10); translate([50,0,0]) cube(10);", part_count=2)["report"]["passed"]


def test_enclosed_hollow_is_not_a_loose_part():
    assert build("difference(){cube(20); translate([5,5,5]) cube(10);}")["report"]["passed"]


def test_too_big_for_the_bed_fails():
    result = build("cube([300,10,10]);")
    assert not result["report"]["passed"]
    assert not check(result, "fits")["ok"]


def test_part_may_be_turned_on_the_bed():
    bed = {"x": 250, "y": 100, "z": 50}
    assert check(build("cube([100,250,10]);", bed=bed), "fits")["ok"]
    assert not check(build("cube([10,10,60]);", bed=bed), "fits")["ok"]


def test_round_bed_checks_the_centered_mesh_footprint():
    bed = {"x": 100, "y": 100, "z": 50, "round": True}
    disk = build("translate([25,-50,0]) cylinder(d=90,h=10,$fn=120);", bed=bed)
    square = build("cube([90,90,10]);", bed=bed)
    assert disk["report"]["passed"]
    assert not check(square, "fits")["ok"]


@pytest.mark.parametrize("bottom", [-10, -1])
def test_geometry_below_the_bed_blocks_approval(bottom):
    result = build(f"translate([0,0,{bottom}]) cube(5);")
    assert not result["report"]["passed"]
    assert not check(result, "on_bed")["ok"]
    assert check(result, "on_bed")["blocking"]


def test_floating_and_wrong_size_only_warn():
    result = build("translate([0,0,5]) cube(10);", expected_size=[30, 10, 10])
    assert result["report"]["passed"]
    assert not check(result, "on_bed")["ok"]
    assert not check(result, "size")["ok"]


def test_open_surface_fails():
    code = "polyhedron(points=[[0,0,0],[10,0,0],[0,10,0],[0,0,10]], faces=[[0,1,2],[0,3,1],[0,2,3]]);"
    try:
        assert not build(code)["report"]["passed"]
    except worker.BuildError:
        pass


def test_syntax_error_is_explained():
    with pytest.raises(worker.BuildError, match="could not build"):
        build("cube([10,10,10);")


def test_empty_model_is_an_error():
    with pytest.raises(worker.BuildError):
        build("x = 1;")


@pytest.mark.parametrize(
    "code",
    [
        'import("/etc/passwd");',
        "include </etc/passwd>\ncube(1);",
        "use <MCAD/gears.scad>\ncube(1);",
        'surface(file="x.png");',
        'import /* sneaky */ ("/etc/passwd");',
    ],
)
def test_reading_files_is_blocked(code):
    with pytest.raises(worker.BuildError, match="not allowed"):
        build(code)


def test_words_in_comments_and_strings_are_fine():
    build('// use (this) to include <things>\necho("import (x)"); cube(5);')


def test_slow_code_is_stopped():
    with pytest.raises(worker.BuildError, match="longer than"):
        worker.run_openscad(
            "minkowski(){sphere(20,$fn=150); sphere(5,$fn=150);} minkowski(){sphere(21,$fn=150); sphere(5,$fn=150);}",
            timeout=2,
        )


@pytest.mark.parametrize("bed", [{}, {"x": "a", "y": 1, "z": 1}, {"x": -1, "y": 1, "z": 1}])
def test_bad_bed_is_rejected(bed):
    with pytest.raises(ValueError):
        worker.build({"code": "cube(1);", "bed": bed})
