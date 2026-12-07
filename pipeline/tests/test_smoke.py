"""Smoke tests: the package imports and the CLI accepts its two jobs."""

import pytest

import pipeline.run as run


def test_run_module_imports() -> None:
    assert set(run.JOBS) == {"hourly", "daily"}


@pytest.mark.parametrize("job", ["hourly", "daily"])
def test_main_runs_job_and_exits_zero(job: str, offline_gassco) -> None:
    # offline_gassco: the hourly job reads a fixture instead of the live feed and writes to tmp_path.
    assert run.main(["--job", job]) == 0


def test_unknown_job_is_rejected() -> None:
    # argparse exits with code 2 on an invalid choice.
    with pytest.raises(SystemExit) as excinfo:
        run.main(["--job", "weekly"])
    assert excinfo.value.code == 2
