from __future__ import annotations

from types import SimpleNamespace

import pytest

from psa_automation.ui.main_window import MainWindow


class Worker:
    def __init__(self, running: bool) -> None:
        self.running = running


def window(*pages: object) -> MainWindow:
    instance = object.__new__(MainWindow)
    instance.pages = {str(index): page for index, page in enumerate(pages)}
    return instance


def test_idle_and_pending_ui_state_do_not_block_update() -> None:
    page = SimpleNamespace(
        runner=Worker(False),
        session=Worker(False),
        automation_busy=True,  # stale UI flag must not be trusted
        pending_rows=12,
    )

    checked = window(page)

    assert checked.active_job_reasons() == ()
    assert checked.has_active_jobs() is False


def test_live_workers_block_update_with_reason() -> None:
    page = SimpleNamespace(task_runner=Worker(True))

    checked = window(page)

    assert checked.active_job_reasons() == ("0.task_runner",)
    assert checked.has_active_jobs() is True


def test_open_manage_hires_dialog_is_checked_but_self_alias_is_not_recursive() -> None:
    page = SimpleNamespace(hires_dialog=None)
    page.hires_dialog = SimpleNamespace(session=Worker(True), import_runner=Worker(False))

    checked = window(page)
    assert checked.active_job_reasons() == ("0.hires_dialog.session",)

    page.hires_dialog = page
    assert window(page).has_active_jobs() is False


@pytest.mark.parametrize("attribute", ("runner", "task_runner", "session", "upload_session", "import_runner"))
def test_each_registered_worker_type_blocks_only_while_running(attribute: str) -> None:
    page = SimpleNamespace(**{attribute: Worker(True)})

    checked = window(page)

    assert checked.has_active_jobs() is True
    assert checked.active_job_reasons() == (f"0.{attribute}",)


def test_pdf_split_worker_is_part_of_upload_activity() -> None:
    page = SimpleNamespace(pdf_split_dialog=SimpleNamespace(runner=Worker(True)))

    checked = window(page)

    assert checked.active_job_reasons() == ("0.pdf_split_dialog.runner",)
