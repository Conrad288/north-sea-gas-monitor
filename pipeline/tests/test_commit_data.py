"""scripts/commit_data.sh: two data runs write the same file, and the second one still ends with a clean push.

The race it handles (docs/architecture.md "Automation"): two triggers start the hourly workflow in the same minute,
the data-writer group queues the second run, the first pushes while the second waits, and the second rebuilds the
same files from older data, so its rebase conflicts. Each test builds a bare "origin" and two clones in tmp_path
(run A and run B, both starting from the same commit) and uses a stub job, a one-line shell command that writes a
value into data/public/meta.json, not the real pipeline. Local git only: no network.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "commit_data.sh"
BRANCH = "main"
CONFLICT_MARKERS = ("<<<<<<<", ">>>>>>>")


def _bash() -> str:
    """Git's bash on Windows (System32\\bash.exe would be WSL, which cannot see these paths), plain bash elsewhere."""
    if os.name == "nt":
        git = shutil.which("git")
        if git:
            # git.exe sits in Git\cmd, Git\bin or Git\<mingw64|ucrt64>\bin; bash.exe in Git\bin.
            for parent in Path(git).parents:
                candidate = parent / "bin" / "bash.exe"
                if candidate.exists() and (parent / "usr").is_dir():
                    return str(candidate)
        pytest.skip("Git for Windows' bash not found")
    found = shutil.which("bash")
    if not found:
        pytest.skip("bash not found")
    return found


@pytest.fixture
def git_env(tmp_path: Path) -> dict[str, str]:
    """An environment with no user or system git config (no autocrlf, no hooks), a fixed identity and no sleeps."""
    empty = tmp_path / "empty.gitconfig"
    empty.write_text("")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=str(empty),
        GIT_AUTHOR_NAME="test-bot",
        GIT_AUTHOR_EMAIL="test-bot@example.invalid",
        GIT_COMMITTER_NAME="test-bot",
        GIT_COMMITTER_EMAIL="test-bot@example.invalid",
        GITHUB_REF_NAME=BRANCH,
        COMMIT_DATA_RETRY_SLEEP="0",
        RERUN_LOG=(tmp_path / "reruns.log").as_posix(),
    )
    return env


def git(cwd: Path, env: dict[str, str], *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True
    ).stdout.strip()


def write_meta(clone: Path, value: str) -> None:
    """What the stub job writes: one line, the same file in every run, so two runs conflict on it."""
    (clone / "data" / "public" / "meta.json").write_text(f'{{"checked_at": "{value}"}}\n', newline="\n")


def stub_job(value: str) -> list[str]:
    """The job command passed to the script: writes `value` into meta.json and logs that it ran."""
    return [
        "sh",
        "-c",
        f"printf '%s\\n' '{{\"checked_at\": \"{value}\"}}' > data/public/meta.json; echo ran >> \"$RERUN_LOG\"",
    ]


@pytest.fixture
def repos(tmp_path: Path, git_env: dict[str, str]) -> tuple[Path, Path, Path]:
    """origin.git with one commit, and clones a and b of it: two runs started from the same commit."""
    origin = tmp_path / "origin.git"
    seed = tmp_path / "seed"
    git(tmp_path, git_env, "init", "-q", "--bare", f"--initial-branch={BRANCH}", str(origin))
    git(tmp_path, git_env, "init", "-q", f"--initial-branch={BRANCH}", str(seed))
    (seed / "data" / "public").mkdir(parents=True)
    (seed / "data" / "history").mkdir(parents=True)
    write_meta(seed, "v0")
    (seed / "data" / "history" / "rows.csv").write_text("day,value\n", newline="\n")
    git(seed, git_env, "add", ".")
    git(seed, git_env, "commit", "-q", "-m", "seed")
    git(seed, git_env, "remote", "add", "origin", str(origin))
    git(seed, git_env, "push", "-q", "origin", BRANCH)
    a, b = tmp_path / "a", tmp_path / "b"
    git(tmp_path, git_env, "clone", "-q", str(origin), str(a))
    git(tmp_path, git_env, "clone", "-q", str(origin), str(b))
    return origin, a, b


def commit_data(clone: Path, env: dict[str, str], job: list[str], message: str = "data: test update") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [_bash(), SCRIPT.as_posix(), message, *job],
        cwd=clone,
        env=env,
        capture_output=True,
        text=True,
    )


def reruns(env: dict[str, str]) -> int:
    log = Path(env["RERUN_LOG"])
    return len(log.read_text().splitlines()) if log.exists() else 0


def assert_no_conflict_markers(*trees: Path) -> None:
    for tree in trees:
        for path in tree.rglob("*"):
            if ".git" in path.parts or not path.is_file():
                continue
            text = path.read_text(errors="replace")
            for marker in CONFLICT_MARKERS:
                assert marker not in text, f"conflict marker {marker!r} in {path}"


def origin_file(origin: Path, env: dict[str, str], path: str) -> str:
    return git(origin, env, "show", f"{BRANCH}:{path}")


def test_second_run_reruns_the_job_on_the_tip_and_pushes(repos, git_env, tmp_path: Path) -> None:
    origin, a, b = repos
    write_meta(a, "run A")
    first = commit_data(a, git_env, stub_job("unused"))
    assert first.returncode == 0, first.stdout + first.stderr
    a_head = git(origin, git_env, "rev-parse", BRANCH)

    # Run B started from the same (now stale) commit and wrote the same file with older data.
    write_meta(b, "run B, stale")
    second = commit_data(b, git_env, stub_job("run B, re-run on the tip"))

    assert second.returncode == 0, second.stdout + second.stderr
    assert "conflicted" in second.stdout
    assert reruns(git_env) == 1
    assert origin_file(origin, git_env, "data/public/meta.json") == '{"checked_at": "run B, re-run on the tip"}'
    # Linear history on top of A's push, nothing forced: A's commit is the parent of B's.
    assert git(origin, git_env, "rev-parse", f"{BRANCH}~1") == a_head
    assert git(b, git_env, "status", "--porcelain") == ""
    clean = tmp_path / "check"
    git(tmp_path, git_env, "clone", "-q", str(origin), str(clean))
    assert_no_conflict_markers(clean, b)


def test_rerun_that_changes_nothing_exits_zero_without_a_commit(repos, git_env) -> None:
    origin, a, b = repos
    write_meta(a, "same data")
    assert commit_data(a, git_env, stub_job("unused")).returncode == 0
    a_head = git(origin, git_env, "rev-parse", BRANCH)

    write_meta(b, "stale data")
    second = commit_data(b, git_env, stub_job("same data"))

    assert second.returncode == 0, second.stdout + second.stderr
    assert "another run already wrote this data" in second.stdout
    assert reruns(git_env) == 1
    assert git(origin, git_env, "rev-parse", BRANCH) == a_head
    assert git(b, git_env, "status", "--porcelain") == ""
    assert_no_conflict_markers(b)


def test_changes_to_different_files_rebase_without_a_rerun(repos, git_env) -> None:
    origin, a, b = repos
    write_meta(a, "run A")
    assert commit_data(a, git_env, stub_job("unused")).returncode == 0

    (b / "data" / "history" / "rows.csv").write_text("day,value\n2026-12-11,1\n", newline="\n")
    second = commit_data(b, git_env, stub_job("unused"))

    assert second.returncode == 0, second.stdout + second.stderr
    assert reruns(git_env) == 0
    assert origin_file(origin, git_env, "data/public/meta.json") == '{"checked_at": "run A"}'
    assert origin_file(origin, git_env, "data/history/rows.csv") == "day,value\n2026-12-11,1"


def test_no_changes_means_no_commit(repos, git_env) -> None:
    origin, a, _ = repos
    before = git(origin, git_env, "rev-parse", BRANCH)
    result = commit_data(a, git_env, stub_job("unused"))
    assert result.returncode == 0
    assert "nothing to commit" in result.stdout
    assert git(origin, git_env, "rev-parse", BRANCH) == before


def test_a_failing_rerun_still_pushes_what_it_wrote_and_fails_the_step(repos, git_env) -> None:
    origin, a, b = repos
    write_meta(a, "run A")
    assert commit_data(a, git_env, stub_job("unused")).returncode == 0

    write_meta(b, "stale")
    failing = stub_job("partial re-run")
    failing[-1] += "; exit 3"
    second = commit_data(b, git_env, failing)

    assert second.returncode == 1
    assert "re-run of the job on the branch tip failed" in second.stdout
    assert origin_file(origin, git_env, "data/public/meta.json") == '{"checked_at": "partial re-run"}'
