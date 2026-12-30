"""Prompt to checked model: ask GPT, build, check, and let GPT repair its own mistakes."""

import json

from .worker_client import BuildFailed

MAX_ATTEMPTS = 3


def fill_prompt(template, values):
    """Only replaces known {names}, so other braces in an edited prompt are left alone."""
    for name, value in values.items():
        template = template.replace("{" + name + "}", str(value))
    return template


def first_message(prompt, clarifications=(), current_code=None):
    if current_code:
        text = f"Existing OpenSCAD code:\n```openscad\n{current_code}\n```\n\nChange requested:\n{prompt}"
    else:
        text = prompt
    for item in clarifications:
        text += f"\n\nYou asked: {item['question']}\nAnswer: {item['answer']}"
    return {"role": "user", "content": text}


def _repair_message(problem):
    return {
        "role": "user",
        "content": f"That code has a problem. Fix it and return the full code.\n\n{problem}",
    }


def failed_checks(report):
    return "\n".join(
        f"- {c['label']}: failed. {c['detail']}"
        for c in report["checks"]
        if c["blocking"] and not c["ok"]
    )


def generate(ask, build, message, progress=lambda text: None, allow_assembly=False):
    """
    ask(messages) returns a design. build(code, expected_size, part_count) returns (stl, report).

    Returns {"question"} when GPT needs an answer, otherwise {"design", "stl", "report",
    "attempts"}. If no attempt passes, the last one that could be built is returned so the
    user can still look at it. Its report says what is wrong.
    """
    messages = [message]
    built = None
    problem = ""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        progress(
            "Designing the part"
            if attempt == 1
            else f"Fixing a problem (try {attempt} of {MAX_ATTEMPTS})"
        )
        design = ask(messages)
        if design["status"] == "needs_clarification":
            if built:
                return built
            return {"question": design["question"] or "Can you describe the part in more detail?"}
        if design.get("assembly_requirements") and not allow_assembly:
            return {
                "question": "This design needs assembly or extra supplies. "
                "Ask for a print-in-place alternative or select Allow extra parts or assembly and confirm.",
                "assembly_requirements": design["assembly_requirements"],
            }

        progress("Building and checking the model")
        try:
            stl, report = build(design["code"], design["expected_size"], design["part_count"])
        except BuildFailed as e:
            problem = str(e)
        else:
            built = {"design": design, "stl": stl, "report": report, "attempts": attempt}
            if report["passed"]:
                return built
            problem = "These print checks failed:\n" + failed_checks(report)

        messages += [
            {"role": "assistant", "content": json.dumps({"code": design["code"]})},
            _repair_message(problem),
        ]

    if built:
        return built
    raise BuildFailed(f"No working model after {MAX_ATTEMPTS} tries. Last problem: {problem}")
