# The installer plan (`install.sh`) — PLAN, not a phase record

> **Status: delivered C1–C7 (2026-12-04).** Owner-reviewed plan with binding amendments; C1–C4
> delivered in the first chunk, C5 (`--with-syntax`), C6 (`--uninstall`) and C7 (dress rehearsal)
> delivered the same day with one named defect fix (report PATH line, below). The text now records
> what shipped; where it says "planned", that part (bare-board C7 leg, whiptail, tarball policy)
> genuinely remains open.
> This is a cross-phase topic file (like `versioning.md` 2026-12-02 and `future-improvements.md`
> 2026-12-03), **not** a numbered phase: no `00`–`23` record is invented, edited or superseded here.
> It is self-contained on purpose — a session with no memory of the planning discussion must be
> able to implement C5–C7 from this file alone. Where it cites other documents, the citations were
> re-verified against the tree on 2026-12-04.

## What this is

`install.sh` at the repository root: a bash installer (system `python3` stdlib only — plus
`tar`, `sed`, `df`/`du` from coreutils) that takes a source tree or a vendor-embedded release
tarball to a working per-user NHSD on a Debian SBC, with:

- **no network at any point** (the vendored wheel closure the `.deb` already ships is the package
  source — the pattern proven by `debian/rules` `override_dh_auto_install`),
- **no writes to system python** (PEP 668 — `--break-system-packages` never appears, ever),
- **no Textual** (Textual is what it installs — `future-improvements.md` §1.11's chicken-and-egg
  rule), no apt/sudo/dpkg transactions, no shell-rc edits, no systemd, no auto-update.

It is an **additional path beside** the `.deb`, not a replacement: the `debian/` machinery is
untouched, and `future-improvements.md` §1.11's "Option B (front the .deb)" remains the owner's
proposed shape for a *different, later* tool whose hard dependency is debt 2.3 (a built 0.1.0
`.deb`). This installer answers the need the .deb route cannot: install without root, without
debhelper, and without the 0.1.0 artifact existing yet.

## The problem it must solve (measured, twice-burned)

Three copies of nhsd can coexist on a box: the dpkg `/opt/nhsd` prefix, the dev checkout run via
`./start_nhsd.sh`, and this installer's user prefix — and the packaged launcher is silently
shadowed by the current directory:

- `python -m nhsd` (and plain `-c "import nhsd"`) put the invoking cwd first on `sys.path`, so
  `/usr/bin/nhsd` **from inside the repo runs the repo tree** — recorded as debt 2.1
  (`future-improvements.md` §2.1) with the 2026-12-03 measurement, re-measured 2026-12-04:
  same binary prints `nhsd 0.1.0` from the repo root and `nhsd 0.0.0` from `/tmp`. Stale-copy
  confusion of exactly this shape has produced two false bug reports.
- Therefore the installer has **one canonical answer to "which copy am I running and how do I
  launch it"**, printed at the end of every successful install, and its own launcher closes the
  shadowing hole structurally (interpreter flags, below) instead of documenting around it.

## The decisions (fixed for v1 by owner review, 2026-12-03/04)

### D1 — location: `~/.local/share/nhsd`, guarded `--prefix`, never `/opt`

- Default prefix **`$HOME/.local/share/nhsd`**: per-user, no root (§9's never-elevate rule binds
  the installer too — `future-improvements.md` §1.11 Constraints), and it cannot collide with the
  dpkg-owned `/opt/nhsd` that `debian/rules` stages.
- `--prefix PATH` is accepted **guardedly**: refused if dpkg claims any component of it
  (`dpkg -S`), if it lies inside the source tree (nested installs recreate the debt-2.1 trap the
  design exists to kill), or if the target exists **without** this installer's `INSTALL-INFO`
  marker (unknown content is never overwritten — §1.11's "no custom install path" concern is
  answered by the guards, the launcher `-P -E` flags and the report, not by removing the flag).
- Layout mirrors the `.deb` prefix exactly (same venv tree shape, same interpreter, same wheel
  bytes → one observable runtime between routes):

  ```
  $PREFIX/                          (a venv tree, created by `python3 -m venv --without-pip`)
    bin/python3 -> /usr/bin/python3
    bin/nhsd, bin/nhsd-tmux         (launcher scripts, absolute-path, -P -E)
    lib/pythonX.Y/site-packages/    (the 9 vendored wheels unpacked + nhsd/ + INSTALL-INFO's version)
    INSTALL-INFO                    (provenance marker: version, source, commit, date, arch, wheels)
  $PREFIX.old/                      (previous install kept for one-step rollback, created on upgrade)
  $PREFIX.build/                    (staging; only exists mid-run, removed on any failure)
  ```

### D2 — venv + fully-offline wheels: `venv --without-pip` + `python3 -m zipfile`, not pip

- `python3 -m venv --without-pip "$PREFIX.build"`, strip `bin/activate*` / `include/` /
  `.gitignore` (the `debian/rules` parity), then for each wheel:
  `python3 -m zipfile -e <wheel> "$SITE/"`, then `tar --exclude=__pycache__ -cf - nhsd | tar -xf -
  -C "$SITE/"` (the repo's own staging recipe, ported), then
  `python3 -m compileall -q -s "$PREFIX.build" -p "$PREFIX" "$SITE"` so tracebacks read the final
  prefix, never the staging ghost.
- Why this and not `pip install --no-index --find-links`: `zipfile -e` needs **neither pip nor
  ensurepip nor python3-pip-whl** — it is pure stdlib on the system interpreter — and it is
  byte-identical in effect to what the shipped `.deb` boots through (the 9-wheel closure unpacks
  its `*.dist-info` metadata alongside, so `importlib.metadata.version("textual")` — which
  `nhsd --version` prints — resolves; measured on the installed 0.0.0 package). pip-with-find-links
  would add a dependency class (bundled-wheel availability on the target image) to buy machinery
  the install never again uses.
- The wheel set is the **exact 9-name MANIFEST of `debian/rules`** (`textual-8.2.8`, `rich-15.0.0`,
  platformdirs, pygments, markdown-it-py, mdit-py-plugins, linkify-it-py, mdurl,
  typing_extensions — all `py3-none-any`); a missing or extra wheel is a refusal, never an
  accident (the rules-file discipline, ported and drift-guarded by a test). If §14's pins move,
  `debian/rules`, `debian/vendor-requirements.txt` **and `install.sh`'s MANIFEST move in the same
  commit** — asserted by `tests/test_installer.py`.

### D3 — extras: `--with-syntax WHEELDIR` delivered (C5, 2026-12-04)

- The syntax extra is 16 binary `tree-sitter*` wheels (textual 8.2.8's own `syntax` metadata,
  re-measured 2026-12-04; **not** part of the vendored 9-wheel core closure — never add them to
  MANIFEST, `debian/vendor` or any pin guard). `--with-syntax DIR` consumes a **user-supplied**
  wheel directory: preflight (5b) validates it against `SYNTAX_NAMES` exactly — every name
  present, no unknowns, no duplicates, and PEP-425 tags usable on *this* interpreter and board.
  Each tag field (python / ABI / platform) may be a **dot-joined compound** (PyPI ships, e.g.,
  `manylinux2014_aarch64.manylinux_2_17_aarch64.manylinux_2_28_aarch64`); a field is usable when
  **ANY** of its components is (`py3` / `cp3NN≤13`; `none` / `abi3` / a usable `cp3NN`;
  `any` / `linux_$ARCH` / `manylinux*_$ARCH` incl. the old no-underscore `manylinux2014_$ARCH`
  form / `musllinux*_$ARCH`). **Core wheels are recognised by PACKAGE NAME at any version** (the
  9 names of MANIFEST) and skipped entirely — the D3 recipe drags in unpinned transitive
  *newer* versions, and the staged prefix must keep its vendored pins, never the downloaded ones.
  **Any mismatch refuses the whole run before a single write** (G1-style: "Nothing was changed.").

> **Defect record (owner's first real `--with-syntax` run, 2026-12-04, solaris/aarch64/cp313).**
> The documented recipe produced **25 wheels**; install.sh refused with
> `platform-manylinux2014_aarch64.manylinux_2_17_aarch64.manylinux_2_28_aarch64-vs-board-aarch64`
> on every tree-sitter wheel and `unknown-wheel` on `markdown_it_py-4.3.0`, `mdit_py_plugins-0.7.0`,
> `platformdirs-4.14.9`. Two causes: (1) the validator treated each tag field as a single tag —
> real PyPI wheels carry dot-joined compound platform fields, and the first component
> (`manylinux2014_aarch64`) also predates the underscore form the case-pattern assumed;
> (2) core-skip matched the exact MANIFEST *filename*, so newer transitive versions under
> different filenames fell through to unknown-wheel. The refusal machinery itself worked:
> nothing was written, every offender was named. Fixed the same day (any-component acceptance;
> core-by-package-name skip), regression-tested with the owner's verbatim filenames
> (`OwnerDeliveredSetTest`: the exact 25-wheel shape installs, cores skipped, pins kept) and
> proven live against the delivered `~/nhsd-syntax-wheels` under a throwaway HOME (16 unpacked,
> 9 skipped, real `.so` grammars import-verified through the staged `-P -E` probe, prefix keeps
> platformdirs 4.12.2 / markdown-it-py 4.2.0 — the downloaded 4.14.9 / 4.3.0 never unpacked).
- Unpack is the same `zipfile -e` loop into the staged site; the staged verify then **imports all
  16 modules** through `python3 -P -E` before the swap, and *without* the flag it proves the
  degradation: an unexpected `tree_sitter` import in a core-only prefix is itself a build failure.
  The report says `INSTALLED — 16 tree-sitter wheels…` or the designed-degradation line, truthfully.
- **Producing the wheel dir (a release-engineering decision NOT made here — no network step is
  ever executed by install.sh):** on a networked box of the same kind run
  `pip download "textual[syntax]==8.2.8" -d WHEELDIR` and carry that directory to the board.
  Whether releases ship arch-matched dirs is the owner's call (known-unknowns 3).
- hunspell is a **system binary** (`nhsd/services/spellcheck.py` shells out; `debian/control`
  declares it `Recommends` with `hunspell-en-gb | -en-us | -en-au`): the installer **probes and
  reports only** (`command -v hunspell`, dictionary dirs), prints the exact optional apt text for
  the admin, and never runs it — the editor's no-squiggles degradation stands verbatim from
  `debian/control`'s description. tmux is probed the same way (`nhsd-tmux` needs it).

### D4 — launcher and the shadowing trap: `-P -E` (decision, recorded 2026-12-04)

- The installed launchers run
  `exec "$PREFIX/bin/python3" -P -E -m nhsd "$@"` (and `-m nhsd.tmux_wrapper`), absolute prefix
  compiled into the script at install time (the `debian/bin/nhsd` idiom, hardened).
- **`-P`** (measured available and effective on the target 3.13.5): removes the cwd from
  `sys.path`, killing debt 2.1's exact failure mode for this route. Note the `.deb` launcher keeps
  its hole — fixing `debian/bin/nhsd` is deliberately **not** in scope (packaging change, debt 2.1
  fix unapproved); this installer closes it on its own door only.
- **`-P` alone is not enough to keep the report honest**: `PYTHONPATH` is still inserted ahead of
  the prefix's `site-packages`, so a stray export could swap the code under the "which copy"
  answer. **`-E`** additionally ignores all `PYTHON*` interpreter environment variables
  (`PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, …).
- **The tradeoff (owner amendment 2, decided here): `-E` also disables deliberately-set
  `PYTHONUTF8` / `PYTHONIOENCODING` / `PYTHONWARNINGS`.** Accepted, evidence-backed:
  `grep` over `nhsd/` finds the codebase reads **none** of these (2026-12-04), Textual/Rich
  negotiate encoding against the real tty rather than interpreter env, and the deployment-box
  priority is determinism — the report's claim must be structurally true, not politely true.
  Anyone who needs interpreter-env control runs the dev route (`./start_nhsd.sh` / `.venv`),
  which is untouched by these flags. The choice is recorded in the launcher comment, this file,
  and the final report.
- Afterwards the user types **`nhsd`** (and `nhsd-tmux`): the installer symlinks
  `$PREFIX/bin/nhsd{,-tmux}` into `~/.local/bin` **only if the slot is empty or already this
  prefix's symlink**; a foreign occupant is reported, never clobbered; **no shell rc is ever
  edited** (§1.11's bashrc prohibition stands — §1.11 item 1.4 aside). If a login shell does not
  resolve `nhsd`, the report prints the exact `export PATH=…` line for the user to add themselves.
> **Defect fixed 2026-12-04 (owner's first real run, verbatim evidence):** the survey printed
> `login shell resolves nhsd to: /home/milentius/.local/bin/nhsd — NOT this install; it shadows
> /home/milentius/.local/bin/nhsd on PATH.` — it compared the literal `type -a` path against
> `$PREFIX/*`, so the installer's **own** symlink counted as foreign. Fixed by `realpath`-resolving
> the path before the comparison; a genuinely foreign `nhsd` earlier on PATH still reports NOT-this-
> install. Both directions are regression-tested (`PathSurveyTest`, plus the rehearsal's install
> step asserting "exactly this install").

- The end-of-install report block prints: installed version + prefix + resolved `nhsd.__file__`
  (measured through the launcher's own `-P -E` flags, from a hostile cwd — the repo root when the
  repo is present), every *other* copy found with its own measured version **run from `/tmp`** so
  shadowing cannot lie (`dpkg -l nhsd` → `/usr/bin/nhsd`; dev checkout → `./start_nhsd.sh`), the
  PATH resolution order from a login shell (`bash -lc 'type -a nhsd'`), the tmux/hunspell/syntax
  probe lines, the verify command (`nhsd --version` from anywhere), the rollback line, and the
  uninstall status.

### D5 — upgrade over an existing install; `--uninstall` delivered (C6, 2026-12-04)

- Re-running `install.sh` = the whole flow again: build `$PREFIX.build` → **verify staged**
  (`$PREFIX.build/bin/python3 -P -E -m nhsd --version` from `/`, pins asserted, `nhsd.__file__`
  asserted under the staging tree — step 6 of the flow below, per owner amendment 4) →
  `mv $PREFIX $PREFIX.old` → `mv $PREFIX.build $PREFIX`. `$PREFIX.old` is kept (single slot: the
  previous `.old` is removed only if it carries our marker; an unmarked `.old` is a refusal) and
  the report prints the one-line rollback (`mv $PREFIX.old $PREFIX`).
- A mid-build failure removes the staging dir and changes **nothing** about the live prefix
  (demonstrated via the script's documented test seam `NHSD_INSTALLER_SIMULATE_FAILURE`).
- **Never deleted, ever**: `~/.config/nhsd`, `~/.local/state/nhsd` (session state, 0700/0600),
  `~/.cache/nhsd`, the desktop's trash, the repo tree, its `.venv`, and anything dpkg owns.
- `--uninstall` (delivered, owner amendment honoured): keys **off the `INSTALL-INFO` marker at
  the given `--prefix`** and never hunts for installs elsewhere — an unmarked or absent target is
  refused byte-identically to install's unknown-directory rule. It removes only the marked
  `$PREFIX`, a marked `$PREFIX.old`, a marked stale `$PREFIX.build`, and `~/.local/bin/nhsd{,-tmux}`
  **only when `readlink -f` resolves them into those trees** (symlinks are handled before the
  trees are deleted, so resolution still works). Unmarked siblings and foreign links are *kept and
  reported*; the run prints Removed / Left-in-place / Deliberately-never-touched. It needs no
  source tree (dispatch precedes `--source` resolution) and never touches `~/.config`, `~/.local/state`,
  `~/.cache`, the repo, `.venv`, or anything dpkg owns.

### D6 — preflight: all read-only, ordered, exact refusals, zero writes on any failure

Every failure path ends with the literal sentence **"Nothing was changed."** and exit code 1
(the mktemp venv-probe dir is the only thing the script may create before those gates, and it is
removed on every path). Checks, in order:

1. **python3 exists** — `command -v python3`.
   `ERROR: no python3 on PATH. This installer needs the Debian system Python 3. Install it first (Debian: sudo apt install python3). Nothing was changed.`
2. **version band 3.13 only** — probe `(3,13) <= sys.version_info[:2] < (3,14)`
   (`pyproject.toml` requires-python `>=3.13`; `debian/control` `python3 (<< 3.14~)`; the closure
   is unverified beyond 3.13).
   `ERROR: python3 X.Y found; nhsd is pinned to python 3.13 (pyproject requires-python >=3.13, debian/control pins python3 <<3.14). The vendored closure is unverified beyond 3.13. Nothing was changed.`
3. **venv usable** — live probe `python3 -m venv --without-pip "$TMP/venv-probe"` (the actual
   failure mode on a bare board, whatever package mechanism causes it; answers the
   known-unknown without assuming a package set).
   `ERROR: 'python3 -m venv --without-pip' failed on this interpreter. On Debian the venv module lives in python3-venv: sudo apt install python3-venv, then re-run. This installer will not run apt for you. Nothing was changed.`
4. **source shape** — `$SOURCE/nhsd/__init__.py`, `$SOURCE/nhsd/__main__.py`,
   `$SOURCE/debian/vendor/` present (`$SOURCE` = directory containing `install.sh`, or `--source`).
   `ERROR: '<path>' is not an nhsd source tree (missing <what>). Nothing was changed.`
5. **wheel closure exact** — the 9 MANIFEST names all present, zero extras (the
   `debian/rules` build-guard port).
   `ERROR: vendored wheel closure incomplete — missing: <list>. Re-fetch once (pip download -r debian/vendor-requirements.txt -d debian/vendor) or use a release tarball that ships debian/vendor. Nothing was changed.`
   `ERROR: vendored wheel closure carries unexpected wheels: <list>. Refusing rather than installing an unverified set. Nothing was changed.`
6. **target sane** — prefix not dpkg-owned (`dpkg -S`, when dpkg exists); not inside the source
   tree; `$PREFIX.build` not left over from an interrupted run; existing `$PREFIX` (and `.old`)
   only accepted with our `INSTALL-INFO`; parent directory writable.
   (Full refusal strings live in `install.sh` and are asserted verbatim by `tests/test_installer.py`.)
7. **disk space** — `df -Pk` on the prefix's filesystem: need = max(payload×8, floor) KiB where
   payload = `du -sk` of `nhsd/` + `debian/vendor/`; floor 153600 KiB, overridable via the
   documented test seam `NHSD_INSTALLER_MIN_FREE_KB`. Both numbers named in the refusal, project
   style ("refused, both numbers named").
8. **architecture** — `uname -m` recorded (never a refusal for the core path: all 9 wheels are
   `py3-none-any`, `debian/control` is `Architecture: all`); becomes load-bearing in C5, where a
   supplied syntax wheel dir must match the board's arch tag.

Plus **non-refusing probes** for the report: `dpkg -l nhsd`, sibling dev-checkout detection,
`command -v tmux hunspell whiptail`, dictionary dir.

### D7 — never-touch list (enforced by what the script contains; grep-asserted by tests)

System python site/dist-packages in any form; anything under `/usr` or `/etc`; the dpkg/apt
database beyond read-only `dpkg -l` / `dpkg -S` queries; `~/.bashrc`, `~/.profile`, any shell rc;
the user's `~/.config/nhsd`, `~/.local/state/nhsd`, `~/.cache/nhsd`, trash; the repo's `debian/`,
`.venv`, and every repo file (the source tree is read-only input); `sudo` (the default path needs
no root; a `--prefix` needing root is refused, never elevated into); `pip`, `curl`, `wget`,
`apt` — as *invocations* (they appear only inside refusal strings and comments, and a test asserts
it).

## Step-by-step flow (v1 as implemented)

1. Parse args (`--prefix`, `--source`, `-h`; recognise-and-refuse `--with-syntax`, `--uninstall`).
2. Preflight 1–7 (D6); arch recorded (8). Zero writes.
3. Create mktemp probe dir once (removed on every exit path; check 3 runs inside it).
4. `venv --without-pip "$STAGE"`; strip activate/include/.gitignore. [fail seam: `venv`]
5. Wheel-exactness was gated; `zipfile -e` loop over the MANIFEST. [seam: `unpack`]
6. `tar` copy `nhsd/` (exclude `__pycache__`) into `$SITE`. [seam: `copy`]
7. `compileall -s "$STAGE" -p "$PREFIX"` on `$SITE`. [seam: `compile`]
8. Write `INSTALL-INFO` (version from `nhsd/__init__.py`'s `__version__` — the single source per
   `architecture/versioning.md`; `git rev-parse --short HEAD` of the source tree if it is a repo
   and git answers, else `unknown`; date, arch, python, wheel list).
9. Write the two `-P -E` launchers with the absolute prefix compiled in. [seam: `launchers`]
10. **Verify before any swap, from neutral cwd `/`**: staged `--version` reports
    `nhsd <version>` + `textual 8.2.8` + `rich 15.0.0`; staged `-c` import of nhsd resolves under
    `$STAGE`. [seam: `verify`] Any failure → remove staging, exit, live prefix untouched.
11. Swap (D5): `.old` rotation, `mv` staging in.
12. `~/.local/bin` symlinks per the empty-or-ours rule; foreign occupants warn, untouched.
13. Environment survey + the canonical report block (D4). Success exit 0.

## Failure modes beyond the preflight refusals

- Any build/verify crash after `$STAGE` exists → trap removes staging, prints "live prefix
  untouched"; proven with the `NHSD_INSTALLER_SIMULATE_FAILURE` seam (leaves no `.build` behind,
  the old prefix still boots).
- Interrupted between the two swap `mv`s → `$PREFIX.old` and/or `$PREFIX` exist; next run's
  target check recognises markers and the report/rollback line name both paths; nothing
  semi-replaced exists because each `mv` is atomic on one filesystem (`$STAGE` is a sibling).
- `nhsd` still resolves to another copy → impossible *for this launcher* (`-P -E`); possible for
  *which `nhsd` the shell finds* — the report prints `type -a nhsd` order truthfully and says
  which one a login shell will run.
- Stale `$PREFIX.build` from a killed run → refusal (D6/6) telling the user to remove it.

## Test design (repo conventions: stdlib `unittest`, real subprocesses, throwaway HOMEs)

`tests/test_installer.py`, following `tests/test_cli.py`'s real-process pattern and
`tests/helpers.py`'s XDG-throwaway discipline — but driving **bash**, never importing the app UI:

- discipline tests (no install runs): `bash -n`; no pip/curl/wget/apt/sudo invocations after
  stripping comments/echo lines; MANIFEST == `debian/rules` MANIFEST == `debian/vendor-requirements.txt`
  pin set; pyproject pins == expected strings; usage documents the refused flags.
- preflight matrix: each D6 refusal tripped individually (PATH-stub python3, version-stub,
  venv-probe stub, wheel removed, wheel added, non-source dir, dpkg-owned prefix [skipUnless dpkg],
  unmarked existing prefix, `NHSD_INSTALLER_MIN_FREE_KB` huge, prefix-inside-source) — assert exit
  code, the exact message, `Nothing was changed.`, and **zero filesystem side effects**.
- lifecycle (one shared throwaway HOME, three install runs): happy install (report block,
  anti-shadowing proof run **from the repo root** with a paired no-flag control that still shows
  the shadowing — the project's paired-control style); upgrade run (`.old` kept, rollback line;
  foreign `~/.local/bin/nhsd` occupant survives with a warning); simulated mid-build failure
  (live prefix + its `--version` untouched, staging cleaned).
- state isolation: real `~/.config/nhsd`, `~/.local/state/nhsd`, `~/.cache/nhsd`, `~/.local/bin`
  stat'd before/after the class; unchanged (or still absent) across every run.

## Known-unknowns (recorded, not assumed)

1. **Bare board with no `python3-venv`**: on trixie `python3.13-venv` pulls `python3-pip-whl`/
   `python3-setuptools-whl` (measured `apt-cache depends`), and the core path needs *neither* —
   but whether `venv --without-pip` alone survives a board missing `python3-venv` entirely is
   untested; D6/3's live probe is the honest answer whatever the mechanism (C7 should test it on a
   fresh image).
2. **ensurepip bundled wheels on other Debian bases** — moot for the core path (no pip); live only
   if a later route wants pip inside the prefix.
3. **ARM/other-board availability of the 16 tree-sitter wheels** — unverified; hence C5 consumes a
   supplied wheel dir and D6/8 records arch; whether release tarballs embed arch-matched syntax
   wheels is a release-engineering owner call, not an installer decision.
4. **`~/.profile` PATH behaviour** varies per box (stock Debian's `~/.profile` prepends
   `~/.local/bin`; modified or exotic profiles may not) — mitigated by the report printing the
   login-shell truth and the always-working full path.
5. **python 3.14+ boards**: the closure is unverified; v1 refuses (matching the deb's `<<3.14`
   pin) until a re-verification happens somewhere else.
6. **Release artifact**: `dpkg-buildpackage -S`'s native tarball already embeds `debian/vendor/`
   (`debian/README.source`) so the tarball route needs no extra packaging work; but no 0.1.0
   artifacts exist on this box yet (debt 2.3) — v1 therefore *also* works from a source tree whose
   `debian/vendor/` was populated once by the documented `pip download` (that fetch is a
   build-side act, never the installer's).

## Chunks and status

| Chunk | Scope | Status |
|---|---|---|
| C1 | skeleton, args, preflight + exact refusals | **delivered 2026-12-04** |
| C2 | staging builder (venv, MANIFEST guard, zipfile loop, tar copy, compileall, INSTALL-INFO) | **delivered** |
| C3 | `-P -E` launchers, swap + rollback, `~/.local/bin` policy, coexistence guards | **delivered** |
| C4 | environment survey + canonical report | **delivered** |
| C5 | `--with-syntax` offline unpack + import-verified extras + honest report line | **delivered 2026-12-04** (whiptail stays out of scope) |
| C6 | `--uninstall`, marker-keyed, with Removed/Kept report | **delivered** |
| C7 | dress rehearsal: install→launch→upgrade→refusal→uninstall cycle, `nhsd-tmux --version` door check | **delivered** as `DressRehearsalTest` + scripted transcript; the *bare-board* `python3-venv` leg stays a fresh-image experiment (known-unknowns 1, detector: D6/3's probe) |

## Explicitly refused (recorded so future sessions don't re-litigate quietly)

- `-P -E` on the **.deb** launcher, or any `debian/` change — packaging is out of scope; debt 2.1
  stays open for the packaged door until the owner decides.
- New `nhsd` CLI flags (e.g. a `--which`) — the four-flag CLI and the scripts set are test-pinned
  (`tests/test_architecture.py`); the report carries what the CLI cannot.
- Fixing `start_nhsd.sh --testing` (debt 2.2) or building the 0.1.0 `.deb` (debt 2.3).
- Any apt automation, elevation, rc-file edits, systemd units, auto-update, installer UI
  (whiptail probing — §1.11's preferred later shape — stayed out; the report is plain text).
- Upgrading a `--with-syntax` prefix *implicitly*: an upgrade re-run without the flag rebuilds
  core only, so the extras go with the replaced prefix and the report says so — re-add with
  `--with-syntax` (recorded behaviour, not a bug).
