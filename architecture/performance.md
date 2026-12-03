# Performance

> Verbatim split of `../architecture.md` — the original document, preserved unchanged AS OF THE
> 2026-10-07 ORIGINAL and authoritative for intent; later rulings and current-state corrections
> live in the map table in `architecture/README.md`. This file copies: §8 "Performance".
> Cross-phase authoritative rules —
> do not move or summarize them. Phase-specific performance measurements are recorded in
> the implementation addenda inside each phase file.
> "§n" references point to numbered sections of the original; see `README.md` for the map.

## 8. Performance

8 GB RAM is not the constraint; single-core CPU, the event loop, and the wire are.

**Likely bottlenecks, ranked:** (1) terminal byte throughput on repaint storms; (2) synchronous
`os.scandir`/`stat` on large or network-mounted trees blocking the loop; (3) window relayout on every reactive
write; (4) unbounded widget/DOM growth (one widget per file row); (5) subprocess churn from tight polling;
(6) Python import cost at startup — keep the import graph shallow because Textual itself is not small.

**Must stay event-driven (never polled):** process exit/streams (asyncio subprocess), file changes
(`FileMonitor`), user input, config changes, notification arrival, window geometry.

**Must run in a worker:** any filesystem walk (`@work(thread=True)`), `subprocess.run`-style capture,
`/proc` reads done in bulk, session/JSON I/O over 1 ms, anything doing hashing or diffing. Async workers for
subprocess/`aio`-friendly work; thread workers for genuinely blocking stdlib calls. Use
`exclusive=True` for the periodic system sweep so a slow tick cannot stack up, and `group=` to name the set of
repeating jobs so one instance runs.

**Must never block the UI thread:** `time.sleep`, sync `open().read()` of unbounded files, `subprocess.run`,
`os.walk`, `psutil`-style iteration over all processes, `requests`, DNS resolution, any C call without a
timeout. Every external call gets a timeout. Enforce with a test that runs the desktop headless under
`PYTHONHASHSEED`-independent conditions and asserts p95 reaction time (see §11 P2 gate).

**Update intervals (defaults, all config-overridable):**

| Item | Interval | Note |
|---|---|---|
| Clock | 1 s | recompute label only when the displayed string changes |
| CPU / load | 2–3 s | `os.getloadavg()` is one syscall; sample `/proc/stat` deltas only |
| Memory | 3–5 s | `/proc/meminfo` is ~1 ms |
| Disk usage | 30 s | `shutil.disk_usage` per mount; mounts are a short cached list |
| Network | 5–10 s | read `/proc/net/dev` deltas; skip entirely if absent |
| Sparkline history | same as source | fixed ring buffer, e.g. 60 samples — never grow unbounded |
| `FileMonitor` | 1–2 s poll, watched dirs only | it is polling; do not watch `/` or `$HOME` root |
| Directory listing | on demand + on notification | never periodic — *P4:* the notification is `DirectoryWatch`, one `FileMonitor` on the directory in view, polled at `files.watch_seconds`; a change coalesces into one refresh if a scan is already running |
| Taskbar/window list | on event only | 0 ms polling |

**Structural rules:** mount only current-workspace windows (§4); prefer `DataTable`/`ListView` for directory
content because they render only visible rows — and note that **`Tree` has no lazy-node API in 8.2.8**
(`set_loading`/`loading` is a spinner, not deferred population), so a big tree must populate each node's
children on expand by hand rather than assuming the widget streams them; never build 50k `Static` rows; reuse
window widgets instead of recreating on focus; cache rendered `Text`/`Content` for the panel; keep `sys.path`
imports lazy for apps not yet opened (Textual's `lazy` module exists — check its API before adopting); profile
with `python -X importtime` for startup and Textual's devtools (`TEXTUAL_DEBUG`, `127.0.0.1:8081`) for frame
time — note devtools needs an SSH port-forward, document it rather than assuming it just works.

