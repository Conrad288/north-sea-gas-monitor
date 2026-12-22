"""Smoke tests: the package imports and the CLI accepts its jobs (topology: see test_topology.py; event_data and
event_study: test_events.py, test_event_study.py; simulator_params: test_simulator_params.py; price_outlook: test_price_outlook.py)."""

import pytest

import pipeline.run as run


def test_run_module_imports() -> None:
    assert set(run.JOBS) == {"hourly", "daily", "topology", "event_data", "event_study", "simulator_params",
                            "price_outlook"}


@pytest.mark.parametrize("job", ["hourly", "daily"])
def test_main_runs_job_and_exits_zero(job: str, offline_gassco, offline_gie, offline_entsog, offline_prices) -> None:
    # offline_*: fixtures instead of the live Gassco feeds, GIE API, ENTSOG API and Yahoo; output in tmp_path.
    assert run.main(["--job", job]) == 0


def test_unknown_job_is_rejected() -> None:
    # argparse exits with code 2 on an invalid choice.
    with pytest.raises(SystemExit) as excinfo:
        run.main(["--job", "weekly"])
    assert excinfo.value.code == 2
