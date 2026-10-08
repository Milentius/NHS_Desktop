"""``nhsd-tmux`` — §7 mitigation 1 delivered as a command (§11 P8).

A dropped SSH link does not run nhsd's ``finally`` blocks (§7). P7 made the session file current
at all times so a *relaunch* restores the desktop; this wrapper makes a *re-attach* enough. It is
the original text, exactly:

    exec tmux new-session -A -s nhsd -- nhsd

*when* tmux exists and we are not already inside tmux; otherwise it simply runs nhsd. tmux's own
``-A`` is the resume: attach the named session when the server already has one, create it when it
does not — so re-running the wrapper after any crash re-joins the living desktop instead of
stacking a second one.

Two deliberate shapes:

* **argv lists, no shell** (§9). The wrapper is a *launch boundary*, not the desktop: it creates
  no child for the desktop to track, signal or reap — `os.execvp` *replaces* this process with
  the tmux client, so the user's shell keeps one command and the SSH session keeps its process
  tree (§7's stated purpose: recover without killing the session). `services/launcher.py` stays
  the only place the desktop itself executes argv.
* **the desktop command is this interpreter** — ``[sys.executable, "-m", "nhsd"]`` — not PATH's
  ``nhsd``. Inside a tmux session the pane's environment belongs to the *server*, which a
  re-attached client does not own; §14's consequence 9 (the two doors must never disagree about
  which interpreter runs) therefore outranks the literal word "nhsd" after ``--``.
"""

from __future__ import annotations

import os
import shutil
import sys
from typing import Mapping, Optional, Sequence

#: The session name §7 asks for: one name, one desktop session, re-attached by ``-A``.
TMUX_SESSION = "nhsd"


def wrapper_argv(
    nhsd_args: "Sequence[str]", *, python: Optional[str] = None, session: str = TMUX_SESSION
) -> list[str]:
    """The exact argv this wrapper execs: tmux's resume-or-create around this nhsd.

    ``--`` ends tmux's option parsing before the desktop's own flags, and the whole thing is a
    list — the command string form (§9 forbids it) is exactly where `--config /x; rm` would live.
    """
    interpreter = sys.executable if python is None else python
    return [
        "tmux",
        "new-session",
        "-A",
        "-s",
        session,
        "--",
        interpreter,
        "-m",
        "nhsd",
        *[str(argument) for argument in nhsd_args],
    ]


def inside_tmux(environ: "Optional[Mapping[str, str]]" = None) -> bool:
    """True when this process is already in a tmux pane — where wrapping again would nest (§7)."""
    env = os.environ if environ is None else environ
    return bool(env.get("TMUX"))


def tmux_available() -> bool:
    """Is tmux on PATH? Without it the wrapper degrades to plain nhsd, never an error (§6)."""
    return shutil.which("tmux") is not None


def main(argv: "Optional[Sequence[str]]" = None) -> int:
    """Wrap nhsd in the survival session, or run the desktop directly when wrapping doesn't apply.

    Flags pass through untouched: `nhsd-tmux --debug --config PATH` starts the same desktop the
    plain command would. On re-attach, tmux resumes the *running* process, so newly given flags
    describe a desktop that already exists — the honest tmux semantic, documented in the README.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if tmux_available() and not inside_tmux():
        launched = wrapper_argv(args)
        try:
            os.execvp(launched[0], launched)  # replaces this process; only returns on failure
        except OSError:  # pragma: no cover - tmux vanished between the check and the exec
            pass  # run the desktop anyway: the wrapper is insurance, never a point of failure
    from nhsd.__main__ import main as run_desktop

    return run_desktop(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
