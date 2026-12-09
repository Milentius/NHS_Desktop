#!/usr/bin/env python3
"""Screenshot pipeline for the public README — one command, one SVG per app.

Boots NHSD under Textual's own test harness (`App.run_test`), stages each app with
demo content, exports an SVG per frame via `save_screenshot`, exits clean. Output
goes to a scratch dir (`/tmp/nhsd-screenshots` by default) for owner review;
nothing here commits anything.

Scrubbing is BY CONSTRUCTION, not cleanup-after:

* `HOME` and every `XDG_*` dir point into the sandbox, so every path that can
  reach the screen (the `cfg:` line, the files app, the tiles' `~` shortcuts,
  trash, the search index, the log file) is a `/tmp/nhsd-screenshots/...` path.
* `socket.gethostname()` is patched before the app is built — the panel identity
  line and `SystemService` read exactly that (shell/panel.py:157,
  services/system.py:313) — so no real host name is ever rendered.
* The terminal stages through a canned byte stream fed via `launch_pty`'s own
  `on_bytes` door — the pty reader's door (apps/terminal/surface.py `feed_bytes`).
  No child is ever spawned: no pty, no shell, nothing to reap, and no real
  program output (tests/fixtures/term/htop.raw leaks the owner's username and is
  deliberately NOT used).
* Staging touches no real user workload: no apt, no Ollama, no `run_command`.

Usage:
    .venv/bin/python tools/make_screenshots.py                 # all frames
    .venv/bin/python tools/make_screenshots.py --app editor    # one frame
    .venv/bin/python tools/make_screenshots.py --list

Size default 120x36: wide enough for the taskbar's right cluster (~34 cells per
shell/taskbar.py's own measurement) plus a readable window list, and 12 rows
above the 80x24 floor give the cascade and the tiled grid room to photograph.
Idempotent: the sandbox and demo tree are rebuilt from scratch every run; SVGs
are overwritten; each frame runs its own fresh app boot so no state leaks
between frames.

Architecture notes honoured: §1/§2 (drives the real shell, mounts nothing custom),
§8 (waits through the pilot with wall-clock budgets — tests/helpers.wait_until's
pattern — never sleep guesses; every stage is bounded and reports instead of
hanging), §7 (no children at all: the terminal door is staged at the `launch_pty`
boundary, so §7's teardown has nothing to reap; the run reports child-pid diffs
as evidence).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import shutil
import socket
import sys
import time
import traceback
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = Path("/tmp/nhsd-screenshots")

FRAMES = [
    "desktop", "editor", "terminal", "files", "settings-desktop",
    "settings-appearance", "about", "dashboard", "search", "startmenu",
    # C4: the `keyhelp` overlay frame became the `help` APP frame — `widgets/keyhelp.py` is
    # retired, and `?` now opens a window the capture stages like any other app.
    "help", "tiling",
]


class Sandbox:
    """Fixed, obviously-synthetic paths so screenshots are stable across runs."""

    def __init__(self, out: Path) -> None:
        self.root = out / "sandbox"
        self.home = out / "demo-home"
        self.projects = self.home / "projects"

    def build(self) -> None:
        for root in (self.root, self.home):
            if root.exists():
                shutil.rmtree(root, ignore_errors=True)
        for part in ("home", "config", "state", "cache", "data"):
            (self.root / part).mkdir(parents=True, exist_ok=True)
        os.environ.update(
            HOME=str(self.home),
            XDG_CONFIG_HOME=str(self.root / "config"),
            XDG_STATE_HOME=str(self.root / "state"),
            XDG_CACHE_HOME=str(self.root / "cache"),
            XDG_DATA_HOME=str(self.root / "data"),
            XDG_CONFIG_DIRS=str(self.root / "etc-xdg"),
        )
        (self.home / "Documents").mkdir(parents=True)
        (self.home / "Downloads").mkdir(parents=True)
        self.projects.mkdir(parents=True)
        fixture = REPO_ROOT / "tools" / "demo" / "notes.md"
        shutil.copyfile(fixture, self.projects / "notes.md")
        (self.projects / "app.py").write_text(
            '"""demo app - screenshot filler, no personal data."""\n\n'
            "def main():\n    print('hello, demo')\n\n\n"
            "if __name__ == '__main__':\n    main()\n",
            encoding="utf-8",
        )
        for name in ("data.csv", "config.json", "deploy.sh", "logo.png",
                     "meeting-notes.txt", "report.pdf", "todo.txt"):
            (self.projects / name).write_text(f"demo content for {name}\n", encoding="utf-8")
        (self.home / "readme.txt").write_text(
            "NHS Desktop demo home - safe to delete.\n", encoding="utf-8")
        (self.home / "demo.md").write_text(
            "# Demo\n\nThis file exists only for README screenshots.\n"
            "It shows the editor with a real buffer and no real data.\n",
            encoding="utf-8",
        )


def child_pids() -> set[int]:
    """Direct children of this process, read from /proc (the door tests use)."""
    found: set[int] = set()
    task_dir = Path(f"/proc/{os.getpid()}/task")
    if task_dir.is_dir():
        for task in task_dir.iterdir():
            try:
                text = (task / "children").read_text(encoding="utf-8")
            except OSError:
                continue
            found.update(int(pid) for pid in text.split())
    return found


async def settle(pilot, turns: int = 4) -> None:
    for _ in range(turns):
        await pilot.pause(0.01)


async def wait_until(pilot, predicate, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await pilot.pause(0.05)
    return bool(predicate())


def install_fake_pty(launcher) -> dict:
    """Stage the terminal at the `launch_pty` boundary.

    Returns a sink dict; `sink["feed"]` is the view's own `on_bytes` callback once
    the terminal window spawns. No child exists, so the §7 teardown and the
    window-close path (`close_pty`) get no-op stubs marked `EXITED` — the same
    end state the real teardown lands on, with nothing ever born."""
    sink: dict = {"feed": None}

    async def fake_launch_pty(argv, *, title="", rows=10, cols=60, term=None,
                              env_extra=None, on_bytes=None):
        from nhsd.services.launcher import Launch, ProcessState
        launch = Launch(id=999_001, argv=tuple(str(a) for a in argv), title=title,
                        state=ProcessState.RUNNING, pid=None)
        launch.pty_raw = on_bytes
        sink["feed"] = on_bytes
        sink["launch"] = launch
        return launch

    def fake_close_pty(launch):
        from nhsd.services.launcher import ProcessState
        launch.pty_raw = None
        launch.state = ProcessState.EXITED
        sink["feed"] = None
        return launch

    launcher.launch_pty = fake_launch_pty
    launcher.close_pty = fake_close_pty
    return sink


def feed_demo_stream(sink: dict, sandbox: Sandbox) -> None:
    """The canned session, in 512-byte chunks through the view's real door."""
    feed = sink.get("feed")
    if feed is None:
        raise RuntimeError("terminal staging door (on_bytes) never registered")
    text = (REPO_ROOT / "tools" / "demo" / "terminal-demo.txt").read_text(encoding="utf-8")
    data = text.encode("utf-8").decode("unicode_escape").encode("latin-1", "backslashreplace")
    for index in range(0, len(data), 512):
        feed(data[index:index + 512])


def context(app):
    from nhsd.shell.context import DesktopContext
    ctx = DesktopContext.for_app(app)
    if ctx is None:
        raise RuntimeError("no DesktopContext mounted - the desktop screen did not start")
    return ctx


def table_rows(app) -> int:
    from textual.widgets import DataTable
    return max((t.row_count for t in app.screen.query(DataTable)), default=0)


# -- frames ---------------------------------------------------------------------

async def frame_desktop(app, pilot, sandbox, sink):
    ctx = context(app)
    await ctx.open_app("editor", path=sandbox.home / "demo.md")
    await ctx.open_app("terminal")
    await wait_until(pilot, lambda: sink["feed"] is not None, timeout=20)
    feed_demo_stream(sink, sandbox)
    await ctx.open_app("files", path=sandbox.projects)
    await settle(pilot, 8)
    await ctx.open_app("editor", path=sandbox.home / "demo.md")  # focus lands on editor
    await settle(pilot, 4)


async def frame_editor(app, pilot, sandbox, sink):
    ctx = context(app)
    await ctx.open_app("editor", path=sandbox.home / "demo.md")
    await settle(pilot, 6)


async def frame_terminal(app, pilot, sandbox, sink):
    ctx = context(app)
    await ctx.open_app("terminal")
    await wait_until(pilot, lambda: sink["feed"] is not None, timeout=20)
    feed_demo_stream(sink, sandbox)
    await settle(pilot, 8)


async def frame_files(app, pilot, sandbox, sink):
    ctx = context(app)
    await ctx.open_app("files", path=sandbox.projects)
    await wait_until(pilot, lambda: table_rows(app) > 3, timeout=20)


async def frame_settings_desktop(app, pilot, sandbox, sink):
    from nhsd.apps.settings.view import SettingsView
    ctx = context(app)
    await ctx.open_app("settings")
    await settle(pilot, 6)
    app.screen.query_one(SettingsView).action_goto_category(3)  # Desktop
    await settle(pilot, 8)


async def frame_settings_appearance(app, pilot, sandbox, sink):
    from nhsd.apps.settings.view import SettingsView
    ctx = context(app)
    await ctx.open_app("settings")
    await settle(pilot, 6)
    app.screen.query_one(SettingsView).action_goto_category(2)  # Appearance
    await settle(pilot, 8)


async def frame_about(app, pilot, sandbox, sink):
    ctx = context(app)
    await ctx.open_app("about")
    await settle(pilot, 12)  # static pane: turns, not a predicate (the text is sync-rendered)


async def frame_dashboard(app, pilot, sandbox, sink):
    ctx = context(app)
    await ctx.open_app("dashboard")
    await settle(pilot, 10)


async def frame_search(app, pilot, sandbox, sink):
    from textual.keys import _character_to_key
    ctx = context(app)
    await ctx.open_app("search")
    await settle(pilot, 6)
    for char in "notes":
        await pilot.press(_character_to_key(char))
    await wait_until(pilot, lambda: table_rows(app) >= 1, timeout=40)


async def frame_startmenu(app, pilot, sandbox, sink):
    ctx = context(app)
    await ctx.open_app("editor", path=sandbox.home / "demo.md")
    await settle(pilot)
    app.screen.action_show_start_menu()
    await settle(pilot, 6)


async def frame_help(app, pilot, sandbox, sink):
    """The Help app (C4): the `?` chord's new destination, opened through the registry."""
    ctx = context(app)
    await ctx.open_app("help")
    await settle(pilot, 6)


async def frame_tiling(app, pilot, sandbox, sink):
    ctx = context(app)
    await ctx.open_app("editor", path=sandbox.home / "demo.md")
    await ctx.open_app("files", path=sandbox.projects)
    await ctx.open_app("about")
    await ctx.open_app("dashboard")
    await settle(pilot, 6)
    app.screen.action_toggle_layout()
    await settle(pilot, 8)


FRAMES_STAGED = {
    "desktop": frame_desktop, "editor": frame_editor, "terminal": frame_terminal,
    "files": frame_files, "settings-desktop": frame_settings_desktop,
    "settings-appearance": frame_settings_appearance, "about": frame_about,
    "dashboard": frame_dashboard, "search": frame_search,
    "startmenu": frame_startmenu, "help": frame_help, "tiling": frame_tiling,
}


def make_app(sandbox: Sandbox):
    from nhsd.app import NhsdApp
    from nhsd.settings import default_config
    config = default_config()
    config.files.root = str(sandbox.home)
    config.search.roots = str(sandbox.home)
    config.shell.workspaces = 2
    return NhsdApp(config=config)


async def run_frame(name: str, sandbox: Sandbox, out_dir: Path, size) -> tuple[str, float]:
    """One frame = one whole fresh app boot: zero state leak between frames."""
    started = time.monotonic()
    app = make_app(sandbox)
    async with app.run_test(size=size) as pilot:
        await settle(pilot, 4)
        sink = install_fake_pty(app.screen.launcher)
        await asyncio.wait_for(FRAMES_STAGED[name](app, pilot, sandbox, sink), timeout=120)
        await settle(pilot, 6)
        app.save_screenshot(filename=f"{name}.svg", path=str(out_dir))
    return name, time.monotonic() - started


def close_nhsd_logging() -> None:
    """Same discipline as tests/helpers.py: the logger sinks point into a sandbox."""
    import logging
    logger = logging.getLogger("nhsd")
    for handler in list(logger.handlers):
        if isinstance(handler, logging.NullHandler):
            continue
        logger.removeHandler(handler)
        handler.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Capture NHSD README screenshots.")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="output directory for SVGs")
    parser.add_argument("--app", help="comma list of frames (see --list)")
    parser.add_argument("--cols", type=int, default=120)
    parser.add_argument("--rows", type=int, default=36)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)

    if args.list:
        print("\n".join(FRAMES))
        return 0

    wanted = FRAMES if not args.app else [n.strip() for n in args.app.split(",") if n.strip()]
    unknown = [n for n in wanted if n not in FRAMES_STAGED]
    if unknown:
        print(f"unknown frame(s): {', '.join(unknown)} (see --list)", file=sys.stderr)
        return 2

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))  # run as `python tools/make_screenshots.py`
    sandbox = Sandbox(out_dir)
    sandbox.build()
    socket.gethostname = lambda: "demo-host"   # before nhsd imports its services

    children_before = child_pids()
    results: list[tuple[str, str, str]] = []
    for name in wanted:
        try:
            _, seconds = asyncio.run(run_frame(name, sandbox, out_dir, (args.cols, args.rows)))
            results.append((name, "captured", f"{seconds:.1f}s"))
        except Exception as error:  # report, never hang the whole run
            traceback.print_exc()
            results.append((name, "FAILED", f"{type(error).__name__}: {error}"))
        finally:
            close_nhsd_logging()

    print(f"\n{'frame':<22}{'status':<11}time")
    print("-" * 44)
    for name, status, info in results:
        print(f"{name:<22}{status:<11}{info}")

    leaked = child_pids() - children_before
    print(f"\nchild processes leaked: {len(leaked)}"
          + (f"  -> {sorted(leaked)}" if leaked else "  (ps-clean)"))
    for path in sorted(out_dir.glob("*.svg")):
        print(f"  {path.name:<24}{path.stat().st_size:>10,} B")
    ok = all(status == "captured" for _, status, _ in results) and not leaked
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
