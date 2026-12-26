# Security policy

## Reporting a vulnerability

Report privately through GitHub's private vulnerability reporting, which is enabled for this repository: open https://github.com/phbui/gpu-lease/security/advisories/new and describe what you found. Do not open a public issue for a vulnerability. You will get a first reply within 14 days. A fix or a documented workaround follows in the next release, and the advisory is published when the fix lands.

## Supported versions

The `main` branch and the most recent tagged release receive fixes. Older tags do not.

## What this software does on your machine

1. **The lock is advisory.** It coordinates programs that use it. It does not stop another program from using the GPU, and it is not an access control.
2. **`run` and `GPU_LEASE_ON_YIELD` start commands with your permissions.** `yield` passes the variable to `sh -c`. Do not set it from text you do not trust.
3. **The state directory decides who can take part.** Anyone who can write to `$GPU_LEASE_DIR`, by default `~/.local/state/gpu-lease`, can take the lock, ask for the GPU or change the holder line. Keep it writable by you alone.
4. **Labels are stored in plain text.** Keep secrets out of them.
5. **It opens no network connection.** A command that you start may do so.

## Scope

In scope: the `gpu-lease` script and the package on PyPI. Out of scope: the commands that you give it, bash, Python and the operating system.
