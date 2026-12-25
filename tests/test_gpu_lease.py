"""Runs the real script against a temporary state directory (GPU_LEASE_DIR). No GPU is needed: the jobs are `sleep`.

The upper time bounds are loose on purpose. They only have to catch a yield that waited out --max-wait, and a tight bound
fails on a loaded machine.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "gpu-lease"


def until(cond, what="the condition", limit=60.0):
    """The first truthy value of cond(). The limit only bounds a hang."""
    end = time.monotonic() + limit
    while not (got := cond()):
        assert time.monotonic() < end, f"{what} did not hold within {limit} s"
        time.sleep(0.05)
    return got


def end_group(p):
    """End a spawned wrapper and its job. The job outlives a killed wrapper on purpose, so p.kill() alone would leave it running."""
    try:
        os.killpg(p.pid, 9)
    except ProcessLookupError:
        pass
    p.wait()


@pytest.fixture
def lease(tmp_path):
    d = tmp_path / "lease"
    d.mkdir()
    base = {k: v for k, v in os.environ.items() if not k.startswith("GPU_LEASE_")}
    base |= {"GPU_LEASE_DIR": str(d), "GPU_LEASE_POLL": "1"}

    def call(*args, **env):
        return subprocess.run([str(SCRIPT), *args], env={**base, **env}, capture_output=True, text=True)

    def spawn(*args):
        return subprocess.Popen([str(SCRIPT), *args], env=base, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    call.dir = d
    call.spawn = spawn
    return call


def _wait_held(lease, want=True):
    until(lambda: (lease("held").returncode == 0) == want, "held" if want else "free")


def _wait_job(lease, p):
    """The pid in the holder line once it is written, which is the job's and never the wrapper's."""
    def look():
        try:
            return int((lease.dir / "holder").read_text().split()[0].removeprefix("pid="))
        except (OSError, ValueError, IndexError):
            return None
    pid = until(look, "a holder line")
    assert pid != p.pid
    return pid


def _start(pid):
    return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]


def test_run_holds_lock_and_held_sees_it(lease):
    p = lease.spawn("run", "--label", "train", "--", "sleep", "30")
    try:
        job = _wait_job(lease, p)
        r = lease("held")
        assert r.returncode == 0
        assert f"pid={job} label=train since=" in r.stdout
    finally:
        end_group(p)


def test_parallel_held_calls_all_report_a_free_lock_as_free(lease):
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: lease("held").returncode, range(400)))
    assert codes.count(1) == 400, f"{codes.count(0)} of 400 calls reported a holder"


def test_run_exits_with_command_code_and_frees_lock(lease):
    r = lease("run", "--label", "x", "--", "bash", "-c", "exit 7")
    assert r.returncode == 7
    assert lease("held").returncode == 1
    assert not (lease.dir / "holder").exists()


def test_second_run_exits_75_naming_holder(lease):
    p = lease.spawn("run", "--label", "train", "--", "sleep", "30")
    try:
        _wait_job(lease, p)
        r = lease("run", "--label", "other", "--wait", "0", "--", "true")
        assert r.returncode == 75
        assert "train" in r.stderr
    finally:
        end_group(p)


def test_run_with_wait_starts_when_the_holder_ends(lease):
    p = lease.spawn("run", "--label", "train", "--", "sleep", "2")
    try:
        _wait_job(lease, p)
        r = lease("run", "--label", "other", "--wait", "60", "--", "echo", "ran")
        assert r.returncode == 0 and r.stdout == "ran\n", r.stderr
    finally:
        end_group(p)


def test_lock_outlives_a_killed_wrapper_and_frees_with_the_job(lease, tmp_path):
    p = lease.spawn("run", "--label", "survivor", "--", "sleep", "60")
    job = _wait_job(lease, p)
    p.kill()
    p.wait()
    try:
        r = lease("run", "--label", "second", "--", "touch", str(tmp_path / "ran"))
        assert r.returncode == 75 and "survivor" in r.stderr, r.stderr
        assert not (tmp_path / "ran").exists(), "a second job shared the GPU"
        assert f"pid={job} label=survivor" in lease("held").stdout
        os.kill(job, 0)
    finally:
        os.kill(job, 9)
    _wait_held(lease, want=False)


def test_a_helper_left_in_the_background_does_not_keep_the_lock(lease):
    r = lease("run", "--label", "x", "--", "bash", "-c", "sleep 60 >/dev/null 2>&1 & echo $!")
    try:
        assert r.returncode == 0
        assert lease("held").returncode == 1
    finally:
        os.kill(int(r.stdout), 9)


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_a_signal_to_the_whole_group_leaves_no_holder_line(lease, sig):
    p = lease.spawn("run", "--label", "train", "--", "sleep", "60")
    job = _wait_job(lease, p)
    assert (lease.dir / "holder").read_text().split()[-1] == "start=" + _start(job)
    os.killpg(p.pid, sig)
    assert p.wait(60) != 0
    assert not (lease.dir / "holder").exists() and lease("held").returncode == 1


def test_sigterm_to_the_wrapper_alone_leaves_the_job_running(lease):
    p = lease.spawn("run", "--label", "train", "--", "sleep", "60")
    try:
        job = _wait_job(lease, p)
        p.terminate()
        time.sleep(1)
        assert p.poll() is None and f"pid={job} " in lease("held").stdout
        os.kill(job, signal.SIGTERM)
        assert p.wait(60) == 128 + signal.SIGTERM
        assert lease("held").returncode == 1
    finally:
        end_group(p)


def test_a_helper_that_outlives_job_and_wrapper_is_named(lease):
    """With the wrapper killed nobody unlocks, so a helper keeps the lock under the pid of a job that has ended."""
    helper = lease.dir / "helper"
    p = lease.spawn("run", "--label", "train", "--", "bash", "-c", 'sleep 61 & echo $! > "$GPU_LEASE_DIR/helper"; exec sleep 62')
    try:
        job = _wait_job(lease, p)
        pid = until(lambda: helper.exists() and helper.read_text().strip(), "the helper")
        r = lease("check")
        assert r.returncode == 0 and "held: pid=" in r.stdout, r.stdout
        p.kill()
        p.wait()
        os.kill(job, 9)
        r = lease("check")
        assert r.returncode == 1 and "the job is gone" in r.stdout and f"holds it: {pid}." in r.stdout, r.stdout
    finally:
        end_group(p)
    _wait_held(lease, want=False)
    r = lease("check")
    assert r.returncode == 0 and r.stdout == "free\n"


@pytest.mark.parametrize("start,code", [("own", 0), ("1", 1)])
def test_check_compares_the_start_time_so_a_reused_pid_is_not_the_job(lease, start, code):
    me = os.getpid()
    (lease.dir / "holder").write_text(f"pid={me} label=train since=x start={_start(me) if start == 'own' else start}\n")
    p = subprocess.Popen(["flock", "--no-fork", str(lease.dir / "lock"), "sleep", "60"])
    try:
        _wait_held(lease)
        assert lease("check").returncode == code
    finally:
        p.kill()
        p.wait()


def test_want_and_wanted_max_age(lease):
    assert lease("wanted").returncode == 1
    assert lease("want", "indexer").returncode == 0
    assert (lease.dir / "want").read_text().strip() == "indexer"
    assert lease("wanted").returncode == 0
    old = time.time() - 100
    os.utime(lease.dir / "want", (old, old))
    assert lease("wanted", "--max-age", "50").returncode == 1
    assert lease("wanted", "--max-age", "500").returncode == 0
    assert lease("clear-want").returncode == 0
    assert lease("wanted").returncode == 1


def test_yield_returns_at_once_when_not_wanted(lease):
    t0 = time.time()
    r = lease("yield", "--min-run", "60", "--max-wait", "300")
    assert r.returncode == 0
    assert time.time() - t0 < 200, "it waited out --max-wait"
    assert not (lease.dir / "last-yield").exists()


def test_yield_returns_at_once_inside_min_run(lease):
    lease("want", "indexer")
    (lease.dir / "last-yield").touch()
    t0 = time.time()
    r = lease("yield", "--min-run", "600", "--max-wait", "300")
    assert r.returncode == 0
    assert time.time() - t0 < 200, "it waited out --max-wait"
    assert "min-run" in r.stdout


def test_the_readme_batch_loop_stops_when_run_gives_up(lease):
    loop = next(b for b in (SCRIPT.parent / "README.md").read_text().split("```bash\n") if b.startswith("for step")).split("```")[0]
    for a, b in [("--wait 900 --", "--wait 1 --"), ("./train_step", "echo ran step")]:
        assert a in loop
        loop = loop.replace(a, b)
    p = lease.spawn("run", "--label", "indexer", "--", "sleep", "60")
    try:
        _wait_job(lease, p)
        env = {**os.environ, "GPU_LEASE_DIR": str(lease.dir), "PATH": f"{SCRIPT.parent}:{os.environ['PATH']}"}
        r = subprocess.run(["bash", "-c", loop], env=env, capture_output=True, text=True)
        assert r.returncode == 75 and "ran step" not in r.stdout
        assert r.stderr.count("busy, held by") == 1, r.stderr
    finally:
        end_group(p)


def test_yield_waits_until_want_cleared(lease):
    lease("want", "indexer")
    threading.Timer(2.0, lambda: lease("clear-want")).start()
    t0 = time.time()
    r = lease("yield", "--min-run", "0", "--max-wait", "300")
    assert r.returncode == 0
    assert 2 <= time.time() - t0 < 200
    assert "yielded" in r.stdout
    assert (lease.dir / "last-yield").exists()


def test_yield_waits_the_whole_max_wait_from_mid_second(lease):
    """A wait counted in clock-second ticks gave up early when it started in the middle of a second."""
    lease("want", "indexer")
    time.sleep((0.4 - time.time()) % 1)
    t0 = time.monotonic()
    r = lease("yield", "--min-run", "0", "--max-wait", "2", GPU_LEASE_POLL="0.1")
    assert 2 <= time.monotonic() - t0 <= 60, r.stdout
    assert r.returncode == 0 and "gave up after" in r.stdout


def test_yield_runs_the_hook_and_ignores_want_age(lease, tmp_path):
    want = lease.dir / "want"
    want.write_text("indexer")
    old = time.time() - 3600
    os.utime(want, (old, old))
    marker = tmp_path / "hook-ran"
    t0 = time.time()
    r = lease("yield", "--min-run", "0", "--max-wait", "60", GPU_LEASE_ON_YIELD=f"touch '{marker}' && sleep 2 && rm -f '{want}'")
    assert r.returncode == 0 and "yielded" in r.stdout, r.stdout + r.stderr
    assert marker.exists() and not want.exists()
    assert 1.5 <= time.time() - t0 < 60, "it waited out --max-wait"


def test_yield_continues_when_nobody_takes_the_gpu(lease):
    lease("want", "indexer")
    t0 = time.time()
    r = lease("yield", "--min-run", "0", "--max-wait", "60", GPU_LEASE_NOHOLDER_GRACE="2")
    assert r.returncode == 0 and "nobody took the GPU" in r.stdout, r.stdout
    assert time.time() - t0 < 60, "it waited out --max-wait"


@pytest.mark.parametrize("hook", ["rm -f '{want}'", ""], ids=["want-cleared", "still-wanted"])
def test_yield_keeps_waiting_while_the_other_job_holds_the_gpu(lease, hook):
    """Neither a cleared want nor the no-holder grace ends the wait while the lock is held. Only --max-wait does."""
    lease("want", "indexer")
    p = lease.spawn("run", "--label", "indexer", "--", "sleep", "60")
    try:
        _wait_job(lease, p)
        env = {"GPU_LEASE_ON_YIELD": hook.format(want=lease.dir / "want"), "GPU_LEASE_NOHOLDER_GRACE": "1"}
        r = lease("yield", "--min-run", "0", "--max-wait", "3", **env)
        assert r.returncode == 0 and "gave up after" in r.stdout, r.stdout
    finally:
        end_group(p)


def test_status_block(lease):
    r = lease("status")
    assert r.returncode == 0
    assert "none (lock free)" in r.stdout
    assert "last-yield: never" in r.stdout
    lease("want", "indexer")
    assert "indexer (age" in lease("status").stdout


@pytest.mark.parametrize("env,where", [({}, ".local/state"), ({"XDG_STATE_HOME": "xdg"}, "xdg")])
def test_the_default_state_directory_follows_xdg(tmp_path, env, where):
    env = {k: str(tmp_path / v) for k, v in env.items()} | {"HOME": str(tmp_path), "PATH": os.environ["PATH"]}
    assert subprocess.run([str(SCRIPT), "held"], env=env).returncode == 1
    assert (tmp_path / where / "gpu-lease" / "lock").exists()


@pytest.mark.parametrize("args", [
    ("run", "--label", "x", "--wait", "1h", "--", "true"),
    ("run", "--label", "x"),
    ("yield", "--min-run", "1.5", "--max-wait", "2"),
    ("yield", "--min-run", "0", "--max-wait", "08"),
    ("wanted", "--max-age", "soon"),
    ("nonsense",),
])
def test_bad_arguments_exit_2(lease, args):
    r = lease(*args)
    assert r.returncode == 2 and r.stderr.startswith("gpu-lease: "), r.stderr


def test_an_unusable_state_directory_is_an_error_and_not_a_busy_gpu(lease, tmp_path):
    (tmp_path / "file").write_text("")
    r = lease("run", "--label", "x", "--", "true", GPU_LEASE_DIR=str(tmp_path / "file"))
    assert r.returncode == 2 and "cannot write" in r.stderr, r.stderr


def test_help_prints_the_commands_only(lease):
    r = lease("help")
    assert r.returncode == 0 and "gpu-lease yield" in r.stdout and "set -uo" not in r.stdout
