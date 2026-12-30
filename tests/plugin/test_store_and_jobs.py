import threading
import time

import pytest
from octoprint_ai.jobs import Busy, Jobs
from octoprint_ai.store import NotFound, Store


def add(store, project=None, passed=True):
    return store.add_version(
        b"stl", "cube(1);", {"passed": passed, "checks": []}, "a cube", {"title": "Cube"}, project
    )


def test_versions_are_kept_side_by_side(tmp_path):
    store = Store(str(tmp_path))
    project, first = add(store)
    _, second = add(store, project)
    assert (first, second) == (1, 2)
    saved = store.project(project)
    assert [v["number"] for v in saved["versions"]] == [1, 2]
    assert saved["versions"][0]["code"] == "cube(1);"
    assert store.file(project, 1, "model.stl") == b"stl"
    assert store.projects()[0]["versions"] == 2


def test_approval_is_per_version_and_needs_passed_checks(tmp_path):
    store = Store(str(tmp_path))
    project, _ = add(store)
    add(store, project, passed=False)
    add(store, project)
    assert store.approved_models() == []
    store.approve(project, 1)
    assert store.approved_models() == [{"project": project, "number": 1, "title": "Cube"}]
    assert store.version(project, 1)["approved"]
    with pytest.raises(ValueError):
        store.approve(project, 2)
    assert store.version(project, 2)["approved"] is None


def test_legacy_below_bed_warning_blocks_approval(tmp_path):
    store = Store(str(tmp_path))
    check = {
        "key": "on_bed", "ok": False, "blocking": False, "detail": "Lowest point is at z = -1.00 mm"
    }
    project, version = store.add_version(
        b"stl", "cube(1);", {"passed": True, "checks": [check]}, "a cube", {"title": "Cube"}
    )
    assert not store.version(project, version)["report"]["passed"]
    with pytest.raises(ValueError, match="did not pass"):
        store.approve(project, version)


def test_paths_cannot_leave_the_folder(tmp_path):
    store = Store(str(tmp_path / "projects"))
    project, _ = add(store)
    for bad in ("..", "../x", "", None, "a" * 32, project + "/.."):
        with pytest.raises(NotFound):
            store.project(bad)
    for name in ("../project.json", "version.json"):
        with pytest.raises(NotFound):
            store.file(project, 1, name)
    with pytest.raises(NotFound):
        store.version(project, 9)


def test_delete(tmp_path):
    store = Store(str(tmp_path))
    project, _ = add(store)
    store.delete(project)
    assert store.projects() == []


def wait(jobs, job, state):
    for _ in range(200):
        if jobs.get(job)["state"] == state:
            return jobs.get(job)
        time.sleep(0.01)
    raise AssertionError(jobs.get(job))


def test_job_result_and_error():
    jobs = Jobs(explain=lambda e: f"explained {e}")
    assert wait(jobs, jobs.start(lambda progress, begin_save: 5), "done")["result"] == 5

    def fail(progress, begin_save):
        raise RuntimeError("x")

    assert wait(jobs, jobs.start(fail), "failed")["error"] == "explained x"
    assert jobs.get("unknown") is None


def test_one_job_at_a_time_and_cancel_stops_before_saving():
    jobs = Jobs(explain=str)
    go = threading.Event()
    finished = threading.Event()
    saved = []

    def work(progress, begin_save):
        try:
            go.wait(5)
            begin_save()
            saved.append(1)
        finally:
            finished.set()

    job = jobs.start(work)
    with pytest.raises(Busy):
        jobs.start(work)
    jobs.cancel(job)
    assert jobs.get(job)["state"] == "cancelling"
    with pytest.raises(Busy):
        jobs.start(work)
    go.set()
    assert finished.wait(5)
    assert saved == []
    wait(jobs, job, "cancelled")


def test_cancellation_does_not_interrupt_an_in_progress_save(tmp_path):
    store = Store(str(tmp_path))
    jobs = Jobs(explain=str)
    saving = threading.Event()
    finish_save = threading.Event()

    def work(progress, begin_save):
        begin_save()
        saving.set()
        assert finish_save.wait(5)
        return add(store)

    job = jobs.start(work)
    try:
        assert saving.wait(5)
        jobs.cancel(job)
        assert jobs.get(job)["state"] == "saving"
        with pytest.raises(Busy):
            jobs.start(work)
    finally:
        finish_save.set()

    project, version = wait(jobs, job, "done")["result"]
    assert store.version(project, version)["code"] == "cube(1);"
