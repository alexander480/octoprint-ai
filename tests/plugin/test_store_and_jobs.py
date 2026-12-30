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
    store.approve(project, 1)
    assert store.version(project, 1)["approved"]
    with pytest.raises(ValueError):
        store.approve(project, 2)
    assert store.version(project, 2)["approved"] is None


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
    assert wait(jobs, jobs.start(lambda progress: 5), "done")["result"] == 5

    def fail(progress):
        raise RuntimeError("x")

    assert wait(jobs, jobs.start(fail), "failed")["error"] == "explained x"
    assert jobs.get("unknown") is None


def test_one_job_at_a_time_and_cancel_stops_before_saving():
    jobs = Jobs(explain=str)
    go = threading.Event()
    finished = threading.Event()
    saved = []

    def work(progress):
        try:
            go.wait(5)
            progress("Saving")
            saved.append(1)
        finally:
            finished.set()

    job = jobs.start(work)
    with pytest.raises(Busy):
        jobs.start(work)
    jobs.cancel(job)
    go.set()
    assert finished.wait(5)
    assert saved == []
    assert jobs.get(job)["state"] == "cancelled"
