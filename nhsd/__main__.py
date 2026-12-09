"""``nhsd`` command line (§2: exactly four flags, no subcommands).

``--help`` and ``--version`` must work without constructing or starting the Textual app, so the app
module is imported lazily in the run path only.
"""

from __future__ import annotations

import argparse
import os
import sys
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nhsd",
        description="Terminal-native desktop for a Linux machine you are already logged into over SSH.",
        epilog="nhsd does not own login or authentication; it runs inside your existing session.",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="print nhsd, Textual and Rich versions plus the detected colour system, then exit",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="verbose logging to the cache log file and a debug marker in the shell",
    )
    parser.add_argument(
        "--config",
        metavar="PATH",
        type=Path,
        default=None,
        help="use PATH instead of ~/.config/nhsd/config.json (not merged with it)",
    )
    return parser


def _dependency_version(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:  # pragma: no cover - impossible in the venv
        return "not installed"


def detected_colour_system() -> str:
    """Ask Rich through `services/theme.py` — the *same* call the desktop's theme downgrade
    makes, and the same answer the About panel prints (§7 "never trust `$TERM` alone", §11 P13:
    one source of truth for the tier, three surfaces reporting it).

    `detect_capability` is Rich's detection with the desktop's forcing (`force_terminal`) and
    the safe-floor mapping — so `--version` on a pipe reports the tier the environment *claims*,
    exactly what the running desktop will paint with, instead of the old non-tty "none". The
    name is imported lazily and `services/theme.py` imports no Textual at module scope: this is
    the function `--version` runs, and the CLI must still never load the framework (§11 P0).
    """
    try:
        from nhsd.services.theme import detect_capability

        return detect_capability().value
    except Exception:  # pragma: no cover - detection failures are environment-specific
        return "unknown"


def version_text() -> str:
    from nhsd import __version__

    term = os.environ.get("TERM", "")
    colorterm = os.environ.get("COLORTERM", "")
    return (
        f"nhsd {__version__}\n"
        f"textual {_dependency_version('textual')}\n"
        f"rich {_dependency_version('rich')}\n"
        f"python {sys.version.split()[0]}\n"
        f"colour system {detected_colour_system()} (TERM={term or 'unset'}"
        f"{f', COLORTERM={colorterm}' if colorterm else ''})"
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.version:
        print(version_text())
        return 0

    # Imported here so --version/--help never load the framework.
    from nhsd.services.logging import setup_logging
    from nhsd.services.config import ConfigService
    from nhsd.services.presets import apply_pending
    from nhsd.services.session import SessionService

    logger = setup_logging(debug=args.debug)
    service = ConfigService(args.config)
    config = service.load()
    # P1 installer-wizard groundwork: a pending presets batch lives in nhsd's own state root and
    # is consumed exactly once HERE — after the load, before the app — so a RESTART-tagged knob is
    # honoured from boot, the changed-signal is None pre-mount (what save() was built for), and the
    # named lines fold into the same config_warnings tuple the desktop already shows (§6: one door).
    service.warnings.extend(apply_pending(service))
    for warning in service.warnings:
        logger.warning("configuration: %s", warning)

    # §7 post-P23 orphan containment (architecture/development-notes.md, 2026-11-29): a previous
    # instance exits now only if its identity is proven from nhsd's own private record AND its
    # terminal is demonstrably destroyed — then this startup records itself for the next one.
    # Refuses on any doubt, never fatal (§6): hygiene must not gate booting the desktop.
    from nhsd.services.instance import reap_orphaned_instances, write_instance_record

    for reaped in reap_orphaned_instances():
        logger.info("reaped orphaned previous desktop instance (pid %s)", reaped)
    write_instance_record()

    if args.debug:
        logger.debug("nhsd starting in debug mode (config: %s)", service.path)
        _note_devtools(logger)

    from nhsd.app import NhsdApp  # noqa: E402 - lazy by design
    from nhsd.services.applications import ApplicationService  # noqa: E402 - lazy with the app

    app = NhsdApp(
        config,
        debug=args.debug,
        config_source=str(service.loaded.source) if service.loaded.source else "",
        config_warnings=tuple(service.warnings),
    )
    # §6/§11 P6: the desktop saves settings through the service that loaded them, so `--config` and
    # the layering decisions survive the running session instead of being re-derived from defaults.
    app.config_service = service
    # §6/§11 P7: the session lives in the *state* root, never the config one — and it is built
    # here, at the launch path, rather than by the screen: tests construct `NhsdApp` without one,
    # and nothing in the suite ever touches the user's real `~/.local/state/nhsd`.
    app.session_service = SessionService()
    # §11 P16: `.desktop` discovery is built here too, never by the screen — a bare `NhsdApp()`
    # (every headless test, every embedder) has no service and so reads no host directory; only
    # the launched desktop scans. The scan itself is a single background worker on the workspace.
    app.applications_service = ApplicationService()
    app.run()
    # §11 P8: "restart desktop" — the standard P7 save already ran on the exit path; the session
    # file is the handoff, and re-exec gives a wedged UI a *fresh interpreter* on the same tty.
    # Nothing here kills the surrounding shell or SSH session (§7's stated purpose).
    if app.restart_requested is True:
        return _re_exec(list(sys.argv[1:] if argv is None else argv))
    return 0


def _re_exec(args: list[str]) -> int:
    """Exit + `nhsd` re-exec, §11 P8's chosen restart mechanism.

    `os.execv` replaces *this* process — no child to track, nothing for the launcher to reap,
    the terminal already restored by the clean exit above. The rebuilt argv is `-m nhsd` with the
    flags as given, so `--config` and `--debug` survive the restart exactly as the P0 CLI
    promises. When exec cannot happen the desktop is *already gone*; say so on the (now
    user-owned) stderr with a non-zero code rather than pretending the restart worked.
    """
    try:
        os.execv(sys.executable, [sys.executable, "-m", "nhsd", *args])
    except OSError as error:  # pragma: no cover - a vanished interpreter path
        print(f"nhsd: restart failed ({error}); start it again with `nhsd`", file=sys.stderr)
    return 3  # reached only when the exec failed (os.execv never returns on success)


def _note_devtools(logger) -> None:
    """Devtools are optional and never started by default (§9).

    Textual 8.2.8 exposes no ``App.enable_devtools`` and ``textual-dev`` is not a declared dependency,
    so ``--debug`` means verbose file logging plus the in-shell marker. Presence is probed without
    importing, because a dependency check must not itself create a dependency: if the dev bridge is
    ever installed, this is the only place that may open 127.0.0.1:8081.
    """
    if find_spec("textual_dev") is None:
        logger.debug("devtools not available: textual-dev is not installed (declared deps stay at 2)")
        return
    logger.debug("textual-dev present; devtools may be attached manually")


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
