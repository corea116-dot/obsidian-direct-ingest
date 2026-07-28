from __future__ import annotations

from pathlib import Path

from obsidian_ingest.watcher import wait_for_quiet


class FakeTime:
    def __init__(self, inbox: Path, change_at: float) -> None:
        self.inbox = inbox
        self.change_at = change_at
        self.now = 0.0
        self.changed = False

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        if self.now >= self.change_at and not self.changed:
            (self.inbox / "new.txt").write_text("new", encoding="utf-8")
            self.changed = True


def test_waits_ninety_seconds_after_the_last_folder_change(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    fake_time = FakeTime(inbox, change_at=30.0)

    wait_for_quiet(
        inbox,
        quiet_seconds=90,
        poll_seconds=10,
        monotonic=fake_time.monotonic,
        sleep=fake_time.sleep,
    )

    assert fake_time.now == 120.0
