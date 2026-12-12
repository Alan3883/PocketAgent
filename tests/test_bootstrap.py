from pathlib import Path

import pytest

from pocketagent.cli import doctor
from pocketagent.paths import PocketError, checked_path, read_regular


def test_doctor_probes_sqlite(tmp_path):
    result = doctor(tmp_path)
    assert result["fts5"] and result["root_exists"] and "langgraph" in result["packages"]


@pytest.mark.parametrize("relative", ["../x", "/x", "C:/x", "a\\b", "x//y", "con.md", "aux .txt", "x.", "x:y", "x\0y"])
def test_unsafe_path(tmp_path, relative):
    with pytest.raises(PocketError):
        checked_path(tmp_path, relative)


def test_reject_link(tmp_path):
    origin = tmp_path / "private"
    origin.write_text("private")
    linked = tmp_path / "alias"
    linked.symlink_to(origin)
    with pytest.raises(PocketError):
        read_regular(linked, 100)


def test_read_bound(tmp_path):
    fixture = Path(__file__).parents[1] / "data/fixtures/risk/policy.md"
    assert b"P-17" in read_regular(fixture, 512)
    with pytest.raises(PocketError):
        read_regular(fixture, 8)
