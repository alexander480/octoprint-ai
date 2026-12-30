"""Finds and changes the named sizes at the top level of OpenSCAD code."""

import math
import re

_ASSIGNMENT = re.compile(
    r"^(?P<before>\s*(?P<name>[A-Za-z_]\w*)\s*=\s*)(?P<value>[-+]?(?:\d+\.?\d*|\.\d+))"
    r"(?P<after>\s*;[ \t]*(?://[ \t]*(?P<comment>.*))?)$"
)
_RANGE = re.compile(r"^\[\s*([-\d.]+)\s*:\s*(?:[-\d.]+\s*:\s*)?([-\d.]+)\s*\]\s*")
_NOISE = re.compile(r'"(?:\\.|[^"\\])*"|//.*$')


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
        low = high = None
        limits = _RANGE.match(label)
        if limits:
            label = label[limits.end() :]
            try:
                low, high = float(limits[1]), float(limits[2])
            except ValueError:
                low = high = None
        parameters[name] = {
            "name": name,
            "label": label or name.replace("_", " ").capitalize(),
            "value": float(match["value"]),
            "min": low,
            "max": high,
        }
    return list(parameters.values())


def _format(value):
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def change_parameters(code, values):
    """Returns the code with new numbers. Raises ValueError for unknown names or bad numbers."""
    if not isinstance(values, dict) or not values:
        raise ValueError("No sizes were given.")
    numbers = {}
    for name, value in values.items():
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{name} must be a number.") from None
        if isinstance(value, bool) or not math.isfinite(number) or abs(number) > 100_000:
            raise ValueError(f"{name} must be a sensible number.")
        numbers[name] = number

    lines = code.splitlines()
    found = set()
    for index, match in list(_top_level_sizes(lines)):
        if match["name"] in numbers:
            found.add(match["name"])
            lines[index] = match["before"] + _format(numbers[match["name"]]) + match["after"]
    missing = set(numbers) - found
    if missing:
        raise ValueError(f"The code has no size called {', '.join(sorted(missing))}.")
    return "\n".join(lines) + "\n"
