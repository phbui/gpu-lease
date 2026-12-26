# gpu-lease

[![PyPI](https://img.shields.io/pypi/v/gpu-lease.svg)](https://pypi.org/project/gpu-lease/)
[![CI](https://github.com/phbui/gpu-lease/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/phbui/gpu-lease/actions/workflows/test.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](https://github.com/phbui/gpu-lease/blob/main/LICENSE)
[![Platform: Linux](https://img.shields.io/badge/platform-linux-blue.svg)](#install)

**A lock for one shared GPU on one Linux machine.** It records who holds the GPU, frees when the job ends, and lets a long batch job step aside between its own steps.

## Why

One GPU often serves a long batch job and a small job that needs it for a few minutes. Started together, they compete for its memory. Started in turn, the small job waits until the long one is finished. `gpu-lease` gives the GPU to one job at a time and gives the long job a point between its steps where it can let the other one in.

## Features

- **One holder at a time.** `run` starts your command under the lock. A second `run` waits as long as you allow, or exits with code 75 and names the holder.
- **No stale locks after a crash.** The kernel holds the lock for the job and drops it when the job ends or crashes. See [How it works](#how-it-works).
- **Stepping aside.** `yield` lets a batch job give up the GPU between steps when another job has asked for it, and `--min-run` limits how often. See [Stepping aside](#stepping-aside).
- **Leftovers are named.** `check` prints the pids of a process that still keeps the lock after its job has gone.
- **One bash script.** It needs no GPU library, no service and no root access.

## Install

```bash
uv tool install gpu-lease
```

`pipx install gpu-lease` works too. The tool is one file, so a copy on your `PATH` also does:

```bash
git clone https://github.com/phbui/gpu-lease && install -Dm755 gpu-lease/gpu-lease ~/.local/bin/gpu-lease
```

It is one bash script. It needs Linux, bash 5 and `flock` from util-linux, and no GPU library.

## Quick start

```bash
gpu-lease run --label train -- sleep 5 &      # stands in for a training job
sleep 1
gpu-lease held
gpu-lease run --label eval -- echo "eval has the GPU"
echo "exit code $?"
gpu-lease run --label eval --wait 60 -- echo "eval has the GPU"
gpu-lease held || echo "free again"
```

Output:

```text
pid=1509970 label=train since=2026-12-24T04:21:08+00:00 start=1315256
gpu-lease: busy, held by pid=1509970 label=train since=2026-12-24T04:21:08+00:00 start=1315256
exit code 75
eval has the GPU
free again
```

## Stepping aside

The batch job runs each step under its own lease and calls `yield` between steps:

```bash
for step in 1 2 3; do
  gpu-lease yield --min-run 1800 --max-wait 900
  gpu-lease run --label train --wait 900 -- ./train_step "$step" || exit
done
```

The other job asks for the GPU, waits for it, and says when it is done:

```bash
gpu-lease want indexer
gpu-lease run --label indexer --wait 3600 -- ./index_batch
gpu-lease clear-want
```

`--min-run 1800` means at least 30 minutes between two yields. `--max-wait 900` means `yield` stops waiting after 15 minutes even if the other job has not finished. `run` then waits for the lock for up to its own `--wait`, here another 15 minutes, and exits with code 75 if it does not get it. `|| exit` ends the batch script when that happens or when a step fails, so no later step runs.

`gpu-lease help` lists every command and environment variable.

## How it works

`run` takes a `flock` on a file and starts your command with that file still open. The kernel keeps the lock while the command runs, even if the `gpu-lease` wrapper is killed, and drops it when the command ends or crashes. A second `run` exits with code 75 and names the holder. State is a few small files in `~/.local/state/gpu-lease`, or in `$GPU_LEASE_DIR`.

## What it does not do

- It does not touch the GPU or see programs started without it. Every job has to use it.
- It does not stop a running job. A job that never calls `yield` is never interrupted.
- It is not a queue. Waiting jobs have no guaranteed order.
- It handles one GPU per state directory, on one machine, for one user. It does not share between users or hosts.
- It does not stop the job when SIGTERM goes to the `gpu-lease run` wrapper alone, as `kill $!` does. The wrapper waits for the job to end. To stop the job, signal the pid that `gpu-lease held` prints, or the whole process group.
- It does not wait for background processes. When the command ends normally, the lock is freed even if a process it started in the background is still running and may still use the GPU.
- If both the wrapper and its job are killed, a background process the job left behind keeps the lock until it ends. `gpu-lease check` names that process.

## Related

- [gflow](https://github.com/AndPuQing/gflow): a job scheduler for one Linux machine with a queue, priorities and time limits. The better choice if you want a real queue.
- [GPU Task Spooler](https://github.com/justanhduc/task-spooler): queues jobs and gives them free GPUs.
- [gpu-lock](https://github.com/mvrozanti/mandragora/tree/master/agent-skills/gpu-lock) and [gpu-cpu-mutex](https://github.com/zionboggan/gpu-cpu-mutex): locks that wrap a command in much the same way.
- [gpu-lockfile-skill](https://github.com/EvanDarwin/gpu-lockfile-skill): a command wrapper for coding agents that share a GPU. It runs waiting jobs in arrival order and lets jobs marked `--shared` run side by side. `gpu-lease` does neither; it adds `yield`, which lets a batch job step aside between steps.
- [gpu-lease by twitzelbos](https://github.com/twitzelbos/gpu-lease): same name, different tool. It pauses named services during a lease.
- [llm-d-rl-time-slicing](https://github.com/llm-d-incubation/llm-d-rl-time-slicing): jobs acquire and yield GPUs at natural break points, on Kubernetes.
- Slurm's [PreemptExemptTime](https://slurm.schedmd.com/preempt.html) sets a minimum run time before preemption, the same idea as `--min-run`.

## Security

The lock is advisory, and every command runs with your permissions. [SECURITY.md](https://github.com/phbui/gpu-lease/blob/main/SECURITY.md) lists what the tool runs and stores on your machine, and how to report a vulnerability privately.

## Contributing

Issues and pull requests are welcome. [CONTRIBUTING.md](https://github.com/phbui/gpu-lease/blob/main/CONTRIBUTING.md) says how to run the tests and what a good change looks like.

```sh
uvx pytest -q
```

## Licence and citation

Apache-2.0, in [LICENSE](https://github.com/phbui/gpu-lease/blob/main/LICENSE). [CITATION.cff](https://github.com/phbui/gpu-lease/blob/main/CITATION.cff) gives the citation for this software, and [CHANGELOG.md](https://github.com/phbui/gpu-lease/blob/main/CHANGELOG.md) tracks releases.

**AI assistance.** Written with Claude Code under my direction.
