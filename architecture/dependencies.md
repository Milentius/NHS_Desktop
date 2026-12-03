# Dependency strategy

> Verbatim split of `../architecture.md` — the original document, preserved unchanged AS OF THE
> 2026-10-07 ORIGINAL and authoritative for intent; later rulings and current-state corrections
> live in the map table in `architecture/README.md`. This file copies: §10 "Dependency strategy".
> Cross-phase authoritative
> rules — do not move or summarize them.
> "§n" references point to numbered sections of the original; see `README.md` for the map.

## 10. Dependency strategy

Target: **two declared runtime dependencies** — `textual`, `rich`, on **Python 3.13+**, installed only into
`.venv` (§0). The count fell from four as the plan sharpened: JSON removed `tomli-w`-class writers, Textual's
own `FileMonitor` removed `watchdog`, and a ~20-line stdlib XDG resolver removed `platformdirs`. Everything
else is refused until a named feature needs it — and "might be useful later" is not a named feature.

### A. Stdlib — use aggressively (no cost, no churn)
`asyncio`, `subprocess`, `pathlib`, `os`, `shutil`, `stat`, `glob`, `tempfile`, `dataclasses`, `enum`,
`typing`, `abc`, `functools`, `itertools`, `collections` (deque ring buffers), `time`, `zoneinfo`, `datetime`,
`locale`, `gettext`, `json` (**config + session + theme files — the whole persistence layer**), `tomllib`
(read-only, if ever needed), `configparser` (no — JSON chosen), `hashlib`, `difflib` (file diff later),
`textwrap`, `unicodedata` (sanitize), `logging`, `signal`, `fcntl`, `termios`, `pty` (terminal app), `struct`,
`resource`, `platform`, `shlex`, `argparse`, `contextlib`, `copy`, `math`, `random` (window cascade jitter),
`pwd` (the `$HOME`-unset fallback in the XDG resolver, §6), `sqlite3` (only if history/search demands an
index), `unittest` (**the test runner** — `TestCase` + `IsolatedAsyncioTestCase`; `pytest` installs trivially
into the venv now, so staying on `unittest` is a choice, not a workaround — see §0).

### B. Textual / Rich — consume before adding anything
Already provides: command palette + providers + fuzzy search, `FileMonitor`, `TextArea`/`document`, `Tree`,
`DataTable`, `DirectoryTree`, `Sparkline`, `Digits`, `ProgressBar`, `TabbedContent`, `OptionList`, `ListView`,
`RichLog`, `Tooltip`, `HelpPanel`, `KeyPanel`, `Header`/`Footer`, themes + `register_theme`, `notify`,
`work`/workers, `Signal`, `reactive`/`var`, timers (`set_interval`), `run_test` for tests, synchronized-output
detection, headless driver. If a proposed feature needs a library, the first question is: *does Textual have
it?* — in this version the answer is often yes.

### C. Declared runtime dependencies — exactly two
| Dep | Why | Keep? |
|---|---|---|
| `textual` | framework | yes |
| `rich` | rendering. Pulled in by textual anyway, but declared explicitly because we import it directly — an undeclared import is a dependency that nothing protects. | yes |

Both install into `.venv` only (§0), and `pyproject.toml` pins them to the versions §0's API checks were
validated against.

Transitive and free (do not declare them; do not import them directly unless needed): `Pygments` (arrives with
Rich, so editor syntax highlighting works today), `markdown-it-py` / `linkify-it-py` / `mdit-py-plugins`
(Textual deps; `MarkdownViewer` available), `typing_extensions`.

| Present on this host but **not in `.venv` and not used** | Reason |
|---|---|
| `pyyaml` (apt-installed in `/usr/lib/python3/dist-packages`) | Persistence is JSON, so there is nothing left for it to do. Not in `pyproject`; importing it fails the dependency test. |
| `platformdirs` (currently in `~/.local`, invisible to the venv) | Replaced by the stdlib XDG resolver in §6. If that resolver grows past ~40 lines, re-adding it is a legitimate, documented decision (§10 E). |
| `python-apt` | Debian system package. Interesting for a future package-manager app (P8), not a dependency we can assume elsewhere. |

### D. Drop from the plan unless a phase demands it
| Dep | Verdict |
|---|---|
| `psutil` | **Not added — measured 2026-10-04 in `docs/psutil-memo.md`.** Original instruction: **Not an architectural dependency (decided).** Measure in P2 what `/proc` + stdlib actually give us: `os.getloadavg()`, `/proc/stat` deltas, `/proc/meminfo`, `shutil.disk_usage()`, `/proc/net/dev`, `os.listdir("/proc")` for pids. Keep it only if it provides something **materially** useful and hard to obtain correctly by hand — realistically that means per-process ownership/trees/uids and network connection tables. The decision is recorded in P2's gate as a written measurement, not a vibe. Note that `.venv` makes installing it trivial (§0), so the only barrier is the justification — the ease of `pip install` is precisely why the memo matters. The measurement found psutil **not faster** at the per-process tables it would have been bought for (5.8 ms vs 5.2 ms for 40 pids — it reads the same files), and slower for uptime and disk; the whole P2 snapshot costs 501 µs at a 3 s cadence. §10's two-package stack holds. |
| `watchdog` | **No.** `textual.file_monitor.FileMonitor` exists and is polling, which is exactly what we want over slow/network FS. Cost of `watchdog`: a C extension + inotify limits + a second mental model. |
| `pillow` | **No.** There is no image display target; there is no framebuffer, and truecolour image rendering in a terminal is a different project. If previews ever matter, use `terminfo`-gated sixel/kitty-protocol probes and defer the dependency. |
| `httpx` | **No.** Nothing in v1 makes network requests. If a weather/net-status widget appears, that is when it is proposed. |
| `orjson` | **No.** Config and session files are tiny; stdlib `json` is not a bottleneck. |
| `tomli-w` | **No.** Persistence is JSON, which needs no writer dependency at all. |
| `pyyaml` | **No** (was "yes" before the JSON decision). Present on the box via apt, but not declared and not imported. |

### E. Future trigger list (each is a decision, not a default)
`tree-sitter` + grammars → editor needs real incremental parsing beyond `TextArea`'s existing highlight.
`keyring` → any feature storing credentials. `dbus-next` → real desktop-notification delivery to a GUI session.
`textual-dev` → **dev only**, never a runtime dep. `aiofiles` → only if streaming reads show up in profiles.
`setproctitle` → nicer `ps` output for the launched desktop; cosmetic.
`platformdirs` → if the §6 XDG resolver accumulates special cases; it is a fair trade, just not one to make by
default. `pytest` → if async test fixtures genuinely reduce duplication; `unittest` is the default (§0).

Rule to enforce in review: a new dependency needs (1) the phase it serves, (2) the stdlib/Textual alternative
considered and why it lost, (3) its transitive footprint on an SBC, and (4) the line in `pyproject.toml` it
justifies. Because `.venv` removes all mechanical friction (§0), the discipline is entirely documentary — that
is what keeps a two-package stack from quietly becoming a twelve-package stack. A test asserts that nothing
imports `yaml` or `platformdirs` and that `pyproject` declares only the two runtime deps.

