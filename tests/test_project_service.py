"""Project summaries for the dashboard."""

import pytest

from core.models import Memory
from core.services import project_service

pytestmark = pytest.mark.django_db


def add(content, *tags):
    return Memory.objects.create(content=content, tags=list(tags), embedding=[0.1] * 768)


def test_empty():
    assert project_service.list_projects() == []
    assert project_service.get_project("x") is None


def test_list_projects():
    add("old", "domain:a", "type:project-status")
    newest = add("new", "domain:a", "type:project-status")
    add("cp", "domain:a", "domain:b", "type:checkpoint")
    last = add("note", "domain:b")
    add("untagged")
    add("blank", "domain:")

    b, a = project_service.list_projects()
    assert (b["domain"], a["domain"]) == ("b", "a")
    assert (a["memory_count"], a["checkpoint_count"]) == (3, 1)
    assert a["status"]["id"] == newest.id and a["status"]["content"] == "new"
    assert (b["memory_count"], b["checkpoint_count"], b["status"]) == (2, 1, None)
    assert b["last_activity"] == last.created_at


def test_get_project_limits_checkpoints_and_matches_the_whole_tag():
    for i in range(22):
        add(f"c{i}", "domain:a", "type:checkpoint")
    add("other", "domain:ab", "type:checkpoint")
    project = project_service.get_project("a")
    assert project["checkpoint_count"] == 22
    assert [c["content"] for c in project["checkpoints"]] == [f"c{i}" for i in range(21, 1, -1)]
    assert project["status"] is None
