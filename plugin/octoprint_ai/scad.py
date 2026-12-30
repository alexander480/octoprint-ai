"""Finds and changes the named sizes at the top level of OpenSCAD code."""

import math
import re

_ASSIGNMENT = re.compile(
    r"^(?P<before>\s*(?P<name>[A-Za-z_]\w*)\s*=\s*)(?P<value>[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)"
    r"(?P<after>\s*;[ \t]*(?://[ \t]*(?P<comment>.*))?)$"
)
_RANGE = re.compile(r"^\[\s*([-\d.]+)\s*:\s*(?:([-\d.]+)\s*:\s*)?([-\d.]+)\s*\]\s*")
_NOISE = re.compile(r'"(?:\\.|[^"\\])*"|//.*$')
_GROUP = re.compile(r"^\{(overall|structure|fit|details)\}\s*")
_SCALED_START = "// AI Print uniform scale\nmodule aip_unscaled_model() {\n"


def _group(name):
    parts = set(name.lower().split("_"))
    if parts & {"hole", "screw", "gap", "clearance", "slot", "pin", "socket", "thread", "fit"}:
        return "fit"
    if parts & {"wall", "base", "floor", "lip", "rib", "support", "thickness"}:
        return "structure"
    if name in {"width", "depth", "height", "length", "diameter", "radius", "size"} or "overall" in parts:
        return "overall"
    return "details"


def _step(value, low, high, given):
    """Slider step: the one in the comment, else whole numbers for whole-number sizes."""
    if given is not None and given > 0:
        return given
    known = [value] + [limit for limit in (low, high) if limit is not None]
    if all(number.is_integer() for number in known):
        return 1
    return 0.1 if low is None or high - low >= 5 else 0.01


def _top_level_sizes(lines):
    """Yields (line index, match) for plain number assignments outside any braces."""
    depth = 0
    in_comment = False
    for index, line in enumerate(lines):
        if in_comment:
            in_comment = "*/" not in line
            continue
        if depth == 0:
            match = _ASSIGNMENT.match(line)
            if match:
                yield index, match
        code = re.sub(r"/\*.*?\*/", "", _NOISE.sub("", line))
        in_comment = "/*" in code
        depth = max(0, depth + code.count("{") - code.count("}"))


def read_parameters(code):
    parameters = {}
    for _, match in _top_level_sizes(code.splitlines()):
        name = match["name"]
        label = (match["comment"] or "").strip()
        low = high = step = None
        limits = _RANGE.match(label)
        if limits:
            label = label[limits.end() :]
            try:
                low, high = float(limits[1]), float(limits[3])
                step = float(limits[2]) if limits[2] else None
            except ValueError:
                low = high = step = None
        group = _GROUP.match(label)
        if group:
            label = label[group.end():]
        value = float(match["value"])
        parameters[name] = {
            "name": name,
            "label": label or name.replace("_", " ").capitalize(),
            "value": value,
            "min": low,
            "max": high,
            "step": _step(value, low, high, step),
            "group": group[1] if group else _group(name),
        }
    return list(parameters.values())


def scale_percent(value):
    try:
        percent = float(value)
    except (TypeError, ValueError, OverflowError):
        percent = 0
    if isinstance(value, bool) or not 1 <= percent <= 1000:
        raise ValueError("Scale must be between 1% and 1000%.")
    return percent


def _scale_footer(percent):
    factor = repr(percent / 100)
    return f"\n}}\nscale([{factor}, {factor}, {factor}]) aip_unscaled_model();\n"


def scaled_code(source, percent):
    if percent == 100:
        return source
    return _SCALED_START + source.rstrip("\n") + _scale_footer(percent)


def unscaled_code(code, percent):
    if percent != 100:
        footer = _scale_footer(percent)
        if code.startswith(_SCALED_START) and code.endswith(footer):
            return code[len(_SCALED_START):-len(footer)] + "\n"
    return code


def change_parameters(code, values):
    """Returns the code with new numbers. Raises ValueError for unknown names or bad numbers."""
    if not isinstance(values, dict) or not values:
        raise ValueError("No sizes were given.")
    numbers = {}
    for name, value in values.items():
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{name} must be a number.") from None
        if isinstance(value, bool) or not math.isfinite(number) or abs(number) > 100_000:
            raise ValueError(f"{name} must be a sensible number.")
        numbers[name] = number

    lines = code.splitlines()
    found = set()
    for index, match in list(_top_level_sizes(lines)):
        if match["name"] in numbers:
            found.add(match["name"])
            text = repr(numbers[match["name"]]).removesuffix(".0")
            lines[index] = match["before"] + text + match["after"]
    missing = set(numbers) - found
    if missing:
        raise ValueError(f"The code has no size called {', '.join(sorted(missing))}.")
    return "\n".join(lines) + "\n"
