# psutil verdict — measured, not assumed

**Phase:** P2 gate deliverable (`architecture.md` §11 P2, §10 D, §14 decision 6).
**Question:** does `/proc` + stdlib give us everything the desktop needs, or is psutil *materially*
useful enough to justify the third declared runtime dependency?
**Answer:** no. **psutil is not added.** The declared runtime set stays `textual` + `rich`.

Everything below was measured on the target machine, not inferred from documentation.

| | |
|---|---|
| Machine | ARM SBC, `aarch64`, kernel `6.6.98-5-aw2511`, 8 CPUs (this dev box *is* the target, §0) |
| Python | 3.13.5, project `.venv` |
| Load at measurement | `0.64 0.41 0.55`, 169–170 live pids |
| psutil measured | 7.2.2, installed **only** into a throwaway venv at `/tmp/nhsd-psutil-probe` |
| Method | 20 warm-up calls, then 400 samples (100–200 for the per-process tables) with `perf_counter_ns`; median, p95 and worst reported. µs. |

The project `.venv` was never given psutil — verified after the measurement:
`.venv/bin/python -c "import psutil"` → `ModuleNotFoundError`, and `pip list` inside it shows only
`textual 8.2.8` / `rich 15.0.0`. Measuring a dependency is not the same as adopting it; the probe venv
was deleted afterwards.

## 1. Every metric the P2 desktop shows, and what it actually costs

| Metric | Where nhsd reads it (P2) | nhsd cost (median / p95) | psutil equivalent | psutil cost (median / p95) | Verdict |
|---|---|---|---|---|---|
| Load average | `os.getloadavg()` | **0.7 / 0.8 µs** | `psutil.getloadavg()` | 0.7 / 0.7 µs | Identical — both wrap `getloadavg(3)`. stdlib. |
| CPU % | `/proc/stat` aggregate `cpu` line, delta between two samples | **148 / 176 µs** | `psutil.cpu_percent()` | 119 / 131 µs | psutil reads the *same file*; its ~30 µs edge is Python-side caching of the previous sample, which nhsd also does (`SystemService._previous_cpu`). Not material. |
| Memory | `/proc/meminfo` → `MemTotal`/`MemAvailable` | **93 / 102 µs** | `psutil.virtual_memory()` | 52 / 54 µs | psutil parses 4 keys instead of ~50; both are under 0.1 ms at a 3 s cadence. |
| Uptime | `/proc/uptime`, first field | **42 / 45 µs** | `psutil.boot_time()` + subtract | 106 / 112 µs | **stdlib 2.5× faster** and gives the unit's real number, not a timestamp to subtract. |
| Disk usage | `shutil.disk_usage(mount)` (`statvfs`) | **2.2 / 2.4 µs** | `psutil.disk_usage()` | 4.0 / 4.2 µs | **stdlib 2× faster.** Both go to the same syscall. |
| Hostname | `socket.gethostname()` | **0.9 / 0.9 µs** | `psutil.hostname()` | ~same | stdlib. |
| Cores | `os.cpu_count()` | **4.6 / 5.6 µs** | `psutil.cpu_count()` | 5.5 / 6.1 µs | stdlib (and it is called once, cached in the snapshot). |
| Distribution name | `/etc/os-release` parsed by hand | **48 / 50 µs** | *no equivalent* | — | stdlib only. |
| Network counters | `/proc/net/dev`, per-interface, loopback excluded | **67 / 72 µs** | `psutil.net_io_counters()` | 79 / 87 µs | **stdlib is faster and gives per-interface rows**; the aggregate is a sum we choose to make. |
| Whole P2 snapshot | all of the above in `SystemService.read_now()` | **501 / 706 µs** | sum of the psutil calls ≈ 360 µs | — | Both are noise: see §3. |

## 2. The one thing psutil is genuinely good at — measured anyway

§10 D predicted the case for psutil would be "per-process ownership/trees/uids and network connection
tables". P2 asks for none of them, but the cost was measured anyway, because that is the number that
would decide a future phase:

| Read | median / p95 / worst |
|---|---|
| `/proc/<pid>/stat` + `status` + `cmdline` for 40 pids, by hand | **5191 / 5437 / 5817 µs** |
| the same 40 pids via `psutil.Process(...).oneshot(cpu_times, memory_info, cmdline)` | **5825 / 6183 / 6492 µs** |
| `/proc/<pid>/stat` for every live pid (169) | **8617 / 9025 / 9317 µs** |
| `psutil.process_iter([pid, name, cmdline, memory_percent])` over all 170 | **24336 / 25310 / 26350 µs** |
| a single `/proc/self/stat` | 47 / 49 / 254 µs |

**psutil is not faster at the thing it was bought for.** It reads the same `/proc` files; the cost is
the syscalls and the variable-size reads, not the parser. Where it wins is *correctness of parsing*
across kernel versions and platforms, and where it loses is the breadth of `process_iter`, which is
exactly the pattern §8 already bans on the event-loop thread.

A process-table app (`ps`-style) is therefore a P8 idea with a measured cost of ~9–25 ms per sweep —
fine in a thread worker on demand, irrelevant to P2, and not made cheaper by adding a dependency.

## 3. Budget check against §8's cadence table

At the shipped cadences, on one core:

- CPU/memory/uptime/net: 501 µs per snapshot every 3 s → **0.017 % of one core.**
- Disk: 2.2 µs every 30 s, run in a thread with a 5 s timeout regardless (a dead NFS mount must not
  freeze the desktop — `SystemService._with_disks`).
- Worst observed single snapshot in these runs: 1.045 ms. Textual's own `SLOW_THRESHOLD` is 500 ms,
  so the whole sample is ~500× inside the "this is slow" line, and psutil's ~140 µs saving is not a
  number this architecture can feel.
- `p95` reaction time during a 6000-entry background scan is asserted in tests
  (`tests/test_workspace.py::ResponsivenessTest`), with a companion test that blocks the loop on
  purpose to prove the measurement can fail.

## 4. `/proc` interfaces investigated, and what was done with them

| Interface | Used? | Why |
|---|---|---|
| `/proc/stat` | **yes** | aggregate `cpu` line only. Per-core rows (`cpu0…cpu7`) are parsed away — nothing renders them, and reading less is §8. |
| `/proc/meminfo` | **yes** | `MemTotal`, `MemAvailable` (kernel ≥ 3.14) with a `MemFree` fallback; `Buffers`/`Cached` deliberately ignored — `MemAvailable` already accounts for them. |
| `/proc/uptime` | **yes** | one float, no syscall needed beyond the read. |
| `/proc/net/dev` | **yes** | per-interface rx/tx byte counters; `lo` excluded by the caller. Absent (container, stripped kernel) ⇒ the metric is skipped, not zeroed (§8). |
| `/proc/loadavg` | fallback | `os.getloadavg()` is one syscall and always available on Linux; the file is the tested path. |
| `/etc/os-release` | **yes** | distribution name. Not `/proc`, but the same "small text file, untrusted" shape, so it is parsed with a key whitelist (§9). |
| `/proc/<pid>/{stat,status,cmdline}` | not in P2 | measured above; needed only by a process-table app (P8). |
| `/proc/<pid>/task/<tid>/children` | rejected | `ptrace`-gated on this kernel (`/proc/sys/kernel/yama`), and `os.killpg` already covers what the launcher needs. |
| `/proc/net/tcp{,6}` | rejected | the connection-table feature §10 D names; no UI asks for it in P2, and it needs state-machine parsing for nothing to render. |
| `/proc/mounts`, `/proc/partitions` | deferred | multi-mount disk reporting is a P4/P8 question about the user's real layout; `DEFAULT_MOUNTS` is `("/",)`, the one mount whose filling up bricks an SBC. |
| `/proc/swaps`, `/proc/vmstat` | rejected | no consumer. §10: "might be useful later" is not a named feature. |
| `/proc/1/comm`, cgroup files | rejected | would answer "am I in a container"; nothing branches on it yet. |

## 5. What psutil would have cost

A third declared runtime dependency (plus its C extension) on a Debian 13 aarch64 box: it must build or
resolve an `aarch64` wheel for every Python patch release, it is untestable in the `.venv`-isolated
CI sense (§0), and §10's two-package stack becomes a three-package stack with a transitive surface of
its own. That is a real, permanent cost. The measurable benefit at P2 is **~140 µs per 3-second tick**
and one parser we chose not to need.

## 6. Trigger to revisit this memo

Per §10 E, psutil earns its line in `pyproject.toml` when a phase actually needs:

- a network **connection table** (`/proc/net/tcp` state machine), or
- a **process table** app with ownership/uids/trees shown per row, or
- support for a **non-Linux** platform (which §0 and §13's anti-goals both rule out).

Until one of those is a named requirement of a named phase, this decision stands: **stdlib + `/proc`,
two declared dependencies.**

## 7. Reproducing these numbers

The benchmark scripts were scratch (`.qwen/tmp/`, not shipped — §2: files live in the tree only when a
phase needs them). To re-measure, keep the same shape:

```python
# median/p95/worst of N samples, after warm-up
samples = []
for _ in range(400):
    t0 = time.perf_counter_ns()
    parse_stat(Path("/proc/stat").read_text())
    samples.append((time.perf_counter_ns() - t0) / 1000.0)
```

and for psutil, install it into a **throwaway** venv so the project environment stays honest:

```
python3 -m venv /tmp/nhsd-psutil-probe
/tmp/nhsd-psutil-probe/bin/python -m pip install psutil
```

Re-run before relying on these figures if the kernel, the CPU count or the metric set changes — §0's
rule is that environment facts are measured, not assumed.
