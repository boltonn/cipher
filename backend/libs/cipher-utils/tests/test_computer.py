"""A laptop on battery is told apart from the same laptop plugged in."""

from pathlib import Path

import pytest

from cipher.utils import computer


@pytest.mark.parametrize(("status", "expected"), [("Discharging\n", True), ("Charging\n", False), ("Full\n", False)])
def test_on_battery_only_while_discharging(tmp_path: Path, status: str, expected: bool) -> None:
    (tmp_path / "BAT1").mkdir()
    (tmp_path / "BAT1" / "status").write_text(status)
    assert computer.is_on_battery(tmp_path) is expected


def test_desktop_has_no_battery(tmp_path: Path) -> None:
    assert not computer.is_on_battery(tmp_path)


def test_battery_timings_are_kept_apart(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(computer, "is_on_battery", lambda: False)
    plugged_in = computer.computer_name()
    monkeypatch.setattr(computer, "is_on_battery", lambda: True)
    assert computer.computer_name() == f"{plugged_in} · on battery"
