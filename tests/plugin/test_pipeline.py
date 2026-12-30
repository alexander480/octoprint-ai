import pytest
from octoprint_ai import pipeline
from octoprint_ai.worker_client import BuildFailed, WorkerUnavailable


def design(code, status="ready", question=""):
    return {
        "status": status, "question": question, "code": code, "title": "T", "summary": "",
        "assumptions": [], "expected_size": [1, 1, 1], "part_count": 1,
    }


def report(passed):
    return {
        "passed": passed,
        "checks": [
            {"key": "solid", "label": "Solid", "ok": passed, "blocking": True, "detail": "has gaps"}
        ],
    }


def run(designs, builds, **options):
    """Plays back saved GPT answers and build results."""
    asked = []
    designs, builds = iter(designs), iter(builds)

    def ask(messages):
        asked.append(list(messages))
        return next(designs)

    def build(code, size, parts):
        result = next(builds)
        if isinstance(result, Exception):
            raise result
        return result

    message = pipeline.first_message("a box")
    return asked, lambda: pipeline.generate(ask, build, message, **options)


def test_first_try_works():
    asked, go = run([design("a")], [(b"stl", report(True))])
    result = go()
    assert (result["stl"], result["attempts"], len(asked)) == (b"stl", 1, 1)


def test_build_error_and_failed_check_go_back_to_gpt():
    asked, go = run(
        [design("a"), design("b"), design("c")],
        [BuildFailed("syntax error line 3"), (b"bad", report(False)), (b"good", report(True))],
    )
    result = go()
    assert (result["stl"], result["attempts"]) == (b"good", 3)
    assert "syntax error line 3" in asked[1][-1]["content"]
    assert "has gaps" in asked[2][-1]["content"]


def test_stops_after_three_tries():
    asked, go = run([design("x")] * 5, [BuildFailed("nope")] * 5)
    with pytest.raises(BuildFailed, match="after 3 tries"):
        go()
    assert len(asked) == 3


def test_last_buildable_model_is_kept_when_none_pass():
    _, go = run(
        [design("a"), design("b"), design("c")],
        [(b"one", report(False)), (b"two", report(False)), BuildFailed("nope")],
    )
    result = go()
    assert result["stl"] == b"two"
    assert not result["report"]["passed"]


def test_question_is_returned():
    _, go = run([design("", "needs_clarification", "Which phone?")], [])
    assert go() == {"question": "Which phone?"}


SCREWS = {**design("screws"), "assembly_requirements": ["Two M3 screws to join the halves"]}


def test_unwanted_assembly_is_sent_back_for_a_redesign():
    asked, go = run([SCREWS, design("plain")], [(b"stl", report(True))])
    assert go()["design"]["code"] == "plain"
    assert "Two M3 screws" in asked[1][-1]["content"]


def test_unwanted_assembly_never_replaces_an_earlier_model():
    _, go = run([design("a"), SCREWS, SCREWS], [(b"first", report(False))])
    assert go()["stl"] == b"first"


def test_user_is_asked_when_every_design_needs_assembly():
    asked, go = run([SCREWS] * 5, [])
    assert go()["assembly_requirements"] == SCREWS["assembly_requirements"]
    assert len(asked) == 3


def test_allowed_assembly_is_built():
    _, go = run([SCREWS], [(b"stl", report(True))], allow_assembly=True)
    assert go()["design"] == SCREWS


def test_worker_outage_does_not_spend_more_gpt_calls():
    asked, go = run([design("a")] * 3, [WorkerUnavailable("down")] * 3)
    with pytest.raises(WorkerUnavailable):
        go()
    assert len(asked) == 1


def test_messages_and_prompt():
    text = pipeline.first_message(
        "wider", [{"question": "How wide?", "answer": "50 mm"}], "cube(1);"
    )["content"]
    assert all(part in text for part in ("cube(1);", "wider", "How wide?", "50 mm"))
    assert pipeline.fill_prompt("{bed_x} {other} {", {"bed_x": 200}) == "200 {other} {"
