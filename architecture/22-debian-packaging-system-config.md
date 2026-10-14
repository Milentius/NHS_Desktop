# P22 — Debian packaging & system/multi-user configuration *(delivered)*

> **Status: delivered 2026-10-13.** Was "proposed (2026-10-08)" — the phase plan below is kept
> as written (§0-checklist discipline), with the delivered note and the implementation addendum
> appended. `§n` references point to the original document, kept outside the repo at
> `~/projects/architecture.md`; see `README.md`.

**Provenance:** §11 P8 items "packaging (`deb`)" and "multi-user/role config"; §0 ("Debian
packaging conventions apply later"); §14 **Still open** — "`/etc/xdg/nhsd` vs `/etc/nhsd` for the
system drop-in … decide in P8, not now." Packaging *is* the moment that open decision becomes
real, so they share a phase.

## Objective

Make `nhsd` a first-class citizen of its Debian host: an installable `.deb`, and a system-layer
configuration story that is actually exercised rather than merely spec'd — and close the §14
open item with a recorded decision.

## Scope

- **`deb` packaging**: a `debian/` tree building a package that runs on Debian 13 — dependency
  handling decided honestly and *measured*: `textual==8.2.8`/`rich==15.0.0` are pip-pinned (§0/§14),
  Debian ships its own python3-textual status which the phase documents; the chosen route (Recommends
  vs vendored-bootstrap vs python3-textual dep) is recorded with the version-drift consequence
  spelled out, and §14's `.venv` decision for *development* is untouched either way.
- **System drop-in, exercised**: a shipped example `/etc/xdg/nhsd/config.json` (site defaults —
  panel toggles, workspace count, theme choice), precedence + "user wins" verified as a packaged
  behaviour, not just a unit test.
- **The open decision closes**: `/etc/xdg/nhsd` vs `/etc/nhsd` is decided **here** per §14's own
  instruction, with rationale (the resolver already implements the XDG-spec route, §6; a plain
  `/etc/nhsd` would need an explicit `XDG_CONFIG_DIRS` story). The decision is recorded in this
  file's delivered-note + CHANGELOG — `decisions.md` stays verbatim (it mirrors the original doc).
- **Multi-user/role configuration, de-risked**: interpret the old item strictly as §6's existing
  layering made real (admin layer + user layer + `--config` escape hatch) — documented admin
  workflow, per-user XDG roots already independent. **No invented role/RBAC system** (§1/§13
  anti-framework; single-user scope §9 unchanged). If a genuine role feature emerges later it
  re-proposes, it isn't smuggled in here.

## Components / files likely involved

`debian/` (new), `docs/` (admin/packaging notes), `util/paths.py` (drop-in path stays as spec'd —
change only if the recorded decision says so, with resolver tests updated), README, `tests/`
(a resolver test that drives `XDG_CONFIG_DIRS` against a fixture system dir already exists per P0
gate; extend for packaged paths).

## Prerequisites

P0 (`00-foundation.md`: resolver + layering + `--config` semantics), the feature set roughly
settled (P8–P21) so the package ships a complete app. i18n (P21) first if a `.pot` ships inside.

## Explicit non-goals

- No apt repository hosting infra, no PPA machinery, no CI pipeline (a build recipe, not a
  release-engineering project), no systemd unit installation (§13 power management stays out of
  *packaging* even though P8 offers in-app actions).
- No multi-tenancy, no file/permission separation beyond the XDG roots + 0600/0700 already
  mandated (§9). No Windows/macOS packaging (anti-goals).
- No changing the two-declared-dependency policy to make packaging convenient (§10's review rule
  applies to the control file too — deviations are the recorded decision, not an accident).

## Acceptance gate

1. `dpkg-buildpackage` (or equivalent documented command) produces a .deb **on this SBC**, which
   installs in a clean user and launches the same desktop (pty spot run); the dependency route's
   version behaviour is *measured and stated* (if Debian's textual ≠ 8.2.8, the gate documents
   exactly what runs and why that is acceptable or what the fallback is).
2. A packaged example drop-in demonstrably changes the defaults for a fresh user, and that user's
   own config wins — proven by tests using a faked `XDG_CONFIG_DIRS`, and once by a real install.
3. The §14 still-open item is **recorded closed** with its rationale in this file + CHANGELOG.
4. `--config` and venv-dev workflows unchanged and green (all old tests pass untouched); README
   and §6 tables reflect whatever the packaging decision was, *by pointer to this phase's record*
   (the original doc stays verbatim).

## Testing / validation expectations

Build-in-place on the SBC; lintian-style findings triaged but not glorified into a gate; the drop-in
precedence tests are the real regression protection for the resolver (`test_paths.py` extended).

## Read before implementing

`00-foundation.md` (§6 resolver rules, P0 gate), `dependencies.md` (§10 rule + §14 pins),
`decisions.md` (still-open item verbatim), `architecture-and-layout.md` (§2 version control — the
`debian/` additions must respect the no-dumping-ground and committed-artifacts rules).

## Relationship to other phases

After features, before the final sweep. P23 verifies the packaged build is what gets swept —
packaging without a following integration pass would leave the .deb and the .venv dev loop
diverging, which is exactly the drift §0 warns about.

---

## Delivered note — what shipped (2026-10-13)

Everything in Scope ran on this box (`solaris`, Debian 13 trixie aarch64, Python 3.13.5): the
`.deb` builds, installs, launches and purges; the drop-in path decision is closed with the
evidence below; the §10 two-dependency policy and §14's pins and `.venv` decision survived
packaging untouched. Three files of packaging logic (`debian/rules`, the two launcher scripts,
`debian/config/site-defaults.json`) plus the metadata the format demands; **zero changes to
`nhsd/` code, `pyproject.toml` or the Makefile**, no third declared dependency, no new settings
feature, no resolver change.

* **§14's still-open item closes at `/etc/xdg/nhsd/config.json` — the spec path the resolver
  already implements.** Evidence, not preference: `paths.system_config_dirs()` defaults to
  `/etc/xdg/<app>` exactly as §6 tables it (P0's `SystemConfigDirsTest` drove a faked
  `XDG_CONFIG_DIRS` root from day one; P0's drop-in-merge and `--config`-skip gates live in
  `tests/test_services.py`); this box's `/etc/xdg` is already where Debian puts system app
  config (KDE/GStreamer files sit there today, root-owned, world-readable). A plain
  `/etc/nhsd` would have required *either* a second resolver root (new code, new precedence
  questions) *or* the package injecting `XDG_CONFIG_DIRS=/etc/nhsd` into the runtime
  environment (a package editing the user's environment — the §14 note's own warning). Neither
  buys anything: a dpkg conffile under `/etc/xdg/nhsd/` is ordinary Debian. P22's
  `PackagedDropInPathTest` pins the decision as a fact of the resolver: unset
  `XDG_CONFIG_DIRS` ⇒ `system_config_files() == [Path("/etc/xdg/nhsd/config.json")]`, the exact
  path the package installs to; `decisions.md` stays verbatim (mirror rule) and points here.
* **The dependency route was measured, and the alternative was crashed on purpose.**
  `apt-cache policy` on this box: `python3-textual` **2.1.2-1**, `python3-rich` **13.9.4-1**
  (+ `python3-platformdirs` 4.3.7, `python3-pygments` 2.18.0, `python3-markdown-it` 3.0.0,
  `python3-typing-extensions` 4.13.2, `python3-linkify-it` 2.0.3, `python3-mdit-py-plugins`
  0.4.2) — versus §14's confirmed pins `textual==8.2.8` / `rich==15.0.0`. Six Textual majors
  of drift is not theoretical: Debian's own closure was unpacked from its `.deb`s and the
  *current* app run against it — imports resolve, then the desktop crash-boots mid-mount:
  `AttributeError: 'WorkspaceScreen' object has no attribute 'query_one_optional'`
  (`shell/workspace.py`, tray sync during the first notification bridge; 2.1.2 also has no
  `textual.command.SystemCommandsProvider`, one of several API names §0 cites only for 8.2.8).
  So: `Depends: python3-textual` would ship a package that installs clean and dies on first
  key — refused by measurement. `Recommends` is worse: apt installs recommends by default, so
  the *default* installed system still runs 2.1.2, and a user who turns recommends off gets an
  ImportError with no path forward at all. Both routes are recorded rejected here.
* **The chosen route: a controlled vendored bootstrap.** The `.deb` carries the *verified*
  closure as data: `/opt/nhsd` is a venv-layout prefix — `bin/python3` → `/usr/bin/python3`,
  `pyvenv.cfg` (`include-system-site-packages = false`), `lib/python3.13/site-packages/` —
  holding `nhsd` itself plus nine pure-Python wheels: the two declared dependencies at their
  §14 pins and the seven transitive wheels they resolve to on the verified machine
  (`platformdirs` 4.12.2, `Pygments` 2.21.0, `markdown-it-py` 4.2.0, `mdit-py-plugins` 0.6.1,
  `linkify-it-py` 2.2.0, `mdurl` 0.1.2, `typing_extensions` 4.16.0 — the `.venv`'s `pip freeze`
  at build time, pinned in `debian/vendor-requirements.txt` and MANIFEST-guarded in
  `debian/rules`). Every wheel is `py3-none-any` (so `Architecture: all` is honest, and the
  build refuses anything else); the wheels are a *re-fetchable build prerequisite*
  (`pip download`, gitignored, never committed — the same §2 rule that forbids committing
  `.venv`); the package never runs pip, never touches `/usr/lib/python3/dist-packages`, and
  needs no network at install. §10's "transitive and free" list, seen from the other side:
  the declared pair stays two, the package just refuses to let apt re-resolve them.
* **What actually runs when the package is installed, and what version drift means here** —
  stated per the phase's own instruction: the installed desktop runs **textual 8.2.8 and rich
  15.0.0 from `/opt/nhsd`**, python 3.13.5 from the system. `nhsd --version` on this box after
  install prints exactly that (0.27–0.30 s wall), and the harness probed the import paths, not
  just the numbers: `textual.__file__` starts with `/opt/nhsd/lib/python3.13/site-packages`,
  `site.ENABLE_USER_SITE is False`, `sys.prefix == /opt/nhsd` — Debian's 2.1.2 and the
  developer's `~/.local` copies are both *structurally invisible*, so drift in apt or in
  `~/.local` cannot change what the packaged app runs. If the system versions differ from the
  tested ones: irrelevant by construction. If the *vendored* versions must change: that is a
  §14 decision — `pyproject.toml` pins, `debian/vendor-requirements.txt` and the
  `debian/rules` MANIFEST move together (the build fails loudly on any drift between them).
  If the venv route were ever found unsuitable the fallback is documented: Debian's python
  minor transition (3.13→3.14) already forces a rebuild (`control` pins `python3 (<< 3.14~)`
  because the prefix carries `lib/python3.13/` and cpython-313 bytecode; `debian/rules` checks
  the build interpreter), and the §0 emergency PYTHONPATH note remains the labelled escape.
* **Development never routes through the package, and the package never routes through
  development.** `make run`/`make test` keep using `.venv/bin/python` exactly as §0 mandates —
  the Makefile and `pyproject.toml` are untouched, and the §10 guard tests
  (`test_pyproject_declares_exactly_two_runtime_dependencies`, the pin test, the import
  greps) pass unmodified. The one rule this phase added is the reverse firewall: the packaged
  prefix is built from *pinned wheels*, not from `.venv` (a gitignored dev environment must
  never become a build input), and the test harness runs the installed doors with cwd pinned
  to `/` — measured reason in the addendum (`python -m` puts CWD on `sys.path`, and booting
  from the repo root would have run the *source* tree while claiming to test the package).
* **The site drop-in ships, is admin-owned, and demonstrably changes a fresh user's
  defaults.** `/etc/xdg/nhsd/config.json` installs as a dpkg conffile (root:root 0644;
  installed md5 `9d4c17b9bf6d462f408e033c27563299`) carrying only keys the current schema
  supports — panel toggles, `shell.workspaces: 2`, `theme.name: "nhsd-night"` state the
  defaults explicitly, and one deliberate deviation makes the layer *visible*:
  `show_terminal_info: false` (the terminal-ID chip is a diagnostic; a lean strip is the
  sane site default over slow links, per the README's own latency notes). The shipped file
  validates with zero warnings, and a test pins that it must keep deviating from the built-in
  defaults somewhere — otherwise the gate's "demonstrably changes" could rot into a no-op.
  Precedence is preserved exactly (proven four ways in `tests/test_packaging.py` + the real
  install below): user wins per key, a malformed site file warns naming its path and degrades
  to defaults *without* touching the user layer, out-of-range admin values clamp like the
  user's would, and `--config PATH` skips the site file and replaces the user file outright.
* **Multi-user/role config is §6's layering made real — and nothing else was invented.** An
  admin supplies site defaults (the conffile); every user's XDG roots are already independent
  (the packaged run writes `~/.config/nhsd` and the 0700/0600 state files under the user's
  own home, proven live); `--config` is the explicit override hatch. No RBAC, no roles, no
  multi-tenancy, no shared sessions, no permission framework, no changes to §9's protections
  (the PTY gate re-asserts session.json 0600 inside a 0700 dir from the *installed* binary).
  The README's new "Debian package & site defaults (P22)" section carries the administrator
  workflow — deploy, `sudoedit`, upgrade, remove — naming which settings belong site-level
  (look-and-bandwidth defaults) versus user-level (paths, bounds, anything §9 confines).
* **Built and validated on this SBC, installed-package-first.** Recipe (also
  `debian/README.source`): `apt install debhelper python3-venv`;
  `.venv/bin/python -m pip download -r debian/vendor-requirements.txt -d debian/vendor`;
  `dpkg-buildpackage -us -uc -b` → `nhsd_0.0.0_all.deb` (4,616,216 bytes, sha256
  `3def4dbcdd36ea585d2d5f2f93e0cef7e895cc64c19ca362db76da4a555a42da`, 2,035 paths,
  Installed-Size 22,055 KiB). **Contents inspected before installing** — that inspection caught
  two real defects (a staging tree `dh_prep` wiped away, and a conffile installed into a
  directory named like the file; addendum). Installed paths: the two launchers (755), the man
  pages, README/changelog/copyright under `/usr/share/doc/nhsd`, the `/opt/nhsd` prefix (all
  files root:root, 644/755, no setuid, no group-writable anything), the conffile. `/var/log/apt/
  history.log` records the install as `Install: nhsd:arm64 (0.0.0)` — **zero** new system
  packages (tmux — the one Recommends — was already present; python3 is the only Depends), and
  `python3-textual` remains *not installed* on a host whose packaged desktop is running: the
  prefix, not apt, is the library supply. The real-PTY gate (`.qwen/tmp/pty_p22.py`,
  9/9 checks, all on `/usr/bin/nhsd` itself, throwaway HOMEs): fresh user boots the installed
  desktop under the site drop-in — panel paints, `ws 1/2`, the terminal-ID segment *absent*
  because the conffile says so — `q` exits 0, termios restored, no survivors; a user file
  re-enabling `show_terminal_info` wins per key while the rest stays site-set; `--config`
  renders the fixture alone (`ws 1/3`, terminal ID back) with the site file skipped;
  `nhsd-tmux` wraps the *packaged* desktop in real isolated-socket tmux, the pane process
  cmdline is `/opt/nhsd/bin/python3 -m nhsd` and its `/proc/<pid>/environ` carries **no
  PYTHONPATH** — the self-contained-prefix choice is what makes P8's server-env rule safe after
  packaging (a PYTHONPATH shim would die inside someone else's tmux server); detach exits 0,
  the session survives, `kill-session` leaves nothing, zero zombies. The admin round trip ran
  live: `sudoedit`-equivalent `workspaces 2→4` in the conffile → next fresh boot shows
  `ws 1/4` (exit 0); same-version reinstall **kept the admin edit**; `dpkg -V` flagged it
  (`??5?????? c /etc/xdg/nhsd/config.json`); `dpkg -r` deleted `/opt/nhsd` and the launchers
  while *preserving the modified conffile*; `dpkg -P` dropped it. Throughout, the real user's
  `~/.config/nhsd/config.json` and `~/.local/state/nhsd/session.json` stayed byte-identical
  (sha256 verified before install, after purge) — the package never reads or writes a home
  directory.
* **Lintian triaged, not glorified.** First run: 2,081 findings — 2,012×`dir-or-file-in-opt`
  and 65×`package-installs-python-pycache-dir` (both *are* the recorded design: /opt is what
  the FHS reserves for a self-contained vendor tree; the `.pyc` are deliberate build-time
  byte-compilation of the vendored pure-Python closure with install-path `co_filename`, which
  keeps first boot cheap on an SBC — `import nhsd.app` from the prefix measured 0.83 s warm,
  37.6 MiB RSS, inside §12's 120 MB budget), 2×`no-manual-page` (fixed for real: two man
  pages written), and one vendored `markdown_it/cli/parse.py` shebang pair (upstream's file,
  upstream's bits). Final run on the shipped `.deb`: **zero reported findings**, with exactly
  four documented overrides (`debian/nhsd.lintian-overrides` carries the rationale inline).
  Known cost of the tag-level overrides: they would also silence a future *accidental* /opt or
  stray `.pyc` — the MANIFEST/pin guards above are the real defence, and this sentence is the
  review note.
* **What the package deliberately does not ship**: no systemd unit (the plan forbade it;
  `dpkg -L` has none), no apt repo or CI, no Windows/macOS story, no `.pot`
  (P21's own relation note said P22 *can* ship it and nothing depends on it; shipping a
  build-generated `.pot` would create a *second*, silently incomplete extraction — pygettext
  cannot see the `ngettext` pairs P21 left manual — so extraction stays the README's documented
  recipe, recorded as a decision not an omission), no tests/fixtures/architecture-docs
  (source-tree-only, verified absent from the binary package), no `.venv`, no user data, and
  no compiled `.so` anywhere — the closure is universal wheels by guard, not by hope.
* **Suite result.** `tests/test_packaging.py` is new (17 tests: the shipped file's schema
  cleanliness, live zero-warning validation, the visible-deviation guarantee, the layering
  matrix through a fake `XDG_CONFIG_DIRS` laid out like the packaged path, `--config`
  semantics, multi-dir merge-order pinned as the existing contract, and five metadata
  cross-checks: rules-MANIFEST ≡ vendor pins ≡ pyproject's declared pair, control's no-
  python3-library-Depends clause, launcher argv shapes, changelog-version ≡ `__version__`).
  `tests/test_paths.py` gained two (its existing 19 run untouched). No existing assertion in
  any file was edited. Targeted re-runs: packaging+paths 36 OK, architecture+cli 70 OK. The
  authoritative final-tree full run: **1622 tests in 3115.4 s — 1620 pass, the only 2 failures
  being exactly the load-sensitive P6/P12 5 MB p95 gates (`test_editor.LargeFileTest`,
  `test_editor.SearchReplacePerfTest`) which pass in isolation on the idle box (re-verified:
  3 tests, OK, 31 s) — the identical behaviour `architecture/21` recorded for the *pre-P22*
  tree's full run. No packaging-related failure exists in the run; the suite grew by exactly
  the 19 tests P22 added (17 + 2), nothing else moving.**

### Where the record differs from the plan

* *Plan: "Debian ships its own python3-textual status which the phase documents; the chosen
  route (Recommends vs vendored-bootstrap vs python3-textual dep)".* Delivered: **vendored
  bootstrap**, with both alternatives measured out rather than argued out (the 2.1.2
  crash-boot is recorded above with its exception and site). The plan's own escape clause —
  "deviations are the recorded decision, not an accident" — is exercised: nothing about the
  declared dependency policy changed; the package adds a *delivery* mechanism, not a
  dependency.
* *Plan: "a shipped example /etc/xdg/nhsd/config.json".* Delivered as the conffile itself,
  not a doc-mentioned sample nobody loads — shipping that would leave "exercised rather than
  merely spec'd" untrue. The admin edits the installed file; the phase proved both the live
  edit (`ws 1/4`) and dpkg's protections around it.
* *Plan: "one by a real install".* Done — and the real install added what unit tests could
  not: conffile preservation semantics, the tmux server-env argument for the prefix layout,
  and the two build defects below.

### Deliberate limits, and what stays recorded rather than silently dropped

Package version `0.0.0` mirrors `nhsd.__version__` (a test pins the equality); real releases
want a version policy — P23's, not this phase's. The `.deb` was installed, purged and
reinstalled on this box; between *different* versions with an edited conffile dpkg will
conffile-prompt (standard behaviour, not exercised — only one version exists to test with).
Autopkgtest/CI stays out (explicit non-goal: a build recipe, not a release-engineering
project); the installed-package gate is this documented scratch harness plus
`tests/test_packaging.py`'s source-side mirrors of its assertions. Upstream ships no LICENSE
file and `pyproject.toml` declares none; `debian/copyright` says so explicitly
(`all-rights-reserved` for nhsd's own files) rather than inventing one, and documents each
vendored wheel's actual license read from its own METADATA/LICENSE. `keys.log` (a tracked
dev scratch file) rides inside the *source* tarball but not the binary package — a P23
hygiene item, noted not touched.

## P22 implementation addendum — the shape, concretely (verified on this box, 2026-10-13)

Facts this phase measured, each of which changed how the phase was built.

* `dpkg-source` **rejects `1.0 native`** — the native format string is `3.0 (native)`; the
  first build died on exactly that line. (`tar-ignore` in `debian/source/options` keeps
  `.venv`, `.qwen`, `__pycache__` and friends out of the native tarball; `-b` builds emit only
  deb/changes/buildinfo — the self-contained source tarball with wheels inside comes from an
  explicit `-S`.)
* **`dh_prep` wipes `debian/nhsd/` between the build and binary phases.** Staging the prefix
  in `override_dh_auto_build` produced a 5.7 KB `.deb` — the guards passed, the build
  "succeeded", and `/opt/nhsd` was simply *not in it*. Caught by the gate's "inspect the
  resulting package contents before installation" clause, which is what that clause is for.
  Staging lives in `override_dh_auto_install` (which runs after `dh_prep`) and the build
  stamps nothing.
* **`dh_install` destinations are directories only**: `debian/config/site-defaults.json
  etc/xdg/nhsd/config.json` installed it as `config.json/site-defaults.json` — a conffile
  inside a *directory named like the conffile*. The drop-in is placed with an explicit
  `install -D -m 0644` in rules instead.
* `python3 -m venv --without-pip` on Debian's system python needs `python3-venv` (installed;
  §0 verified it) and produces `bin/python3` as an **absolute symlink to `/usr/bin/python3`**
  with `pyvenv.cfg` `include-system-site-packages = false` — that is the whole isolation story:
  `~/.local` (whose textual is coincidentally also 8.2.8 but could drift) and dist-packages
  (whose 2.1.2 is the crash) are both unimportable by construction, and the prefix is
  architecture-identical because nothing of it is compiled.
* **Wheels unpack with stdlib only** (`python3 -m zipfile -e`); `*.dist-info` rides along,
  which is *load-bearing*: `--version` reads `importlib.metadata` and would print
  "not installed" for a prefix built from bare package directories. Byte-compilation uses
  `compileall -s debian/nhsd -p /` — measured against a synthetic tree that `co_filename`
  lands as `/opt/nhsd/...` (a traceback that names the build directory is a small lie in the
  one place users debug).
* **`python -m nhsd` puts CWD first on `sys.path`.** The PTY harness booting `/usr/bin/nhsd`
  from the repo root would import the *source* `nhsd/` package and "pass" while testing
  nothing packaged. Every harness launch goes through `sh -c 'cd / && exec /usr/bin/nhsd
  "$@"'`; any future installed-package automation must do the same or be labelled suspect.
* **tmux's pane inherits the *server's* environment, not the launcher's** — P8's own
  documented reason for execing `sys.executable -m nhsd`. With a PYTHONPATH shim the packaged
  desktop would die inside an already-running tmux server; with the prefix it cannot: the pane
  ran `/opt/nhsd/bin/python3 -m nhsd` with no PYTHONPATH present (asserted via
  `/proc/<pid>/environ`). This is the measured answer to the plan's "version-drift consequence
  spelled out" for the wrapper path.
* **lintian override-file grammar bites**: continuation lines are *parsed as tag names*
  (writing a rationale as a folded sentence produced `E: alien-tag crash-boots` — the tag for
  a rejected dependency became a lintian tag); reasons belong in `#` comments. Path wildcards
  must match the whole description including the `[...]` wrapper (`*markdown_it/cli/parse.py*`,
  star on both ends).
* **Debian-version drift, concretely, in the closure this app needs**: 2.1.2 vs 8.2.8 differs
  even in *which attributes exist on the shell* (`query_one_optional` — a years-younger API);
  the same run that crash-booted the desktop still printed `--version` fine, which is how a
  Recommends-style package would have looked healthy at install and died on first paint.
* The site file deviates on exactly one key (`show_terminal_info`) and a *test* requires it to
  keep deviating somewhere (`test_changes_at_least_one_builtin_default`) — "the example mirrors
  the built-ins perfectly" would otherwise turn the packaged gate into a no-op nobody notices.
* `Rules-Requires-Root: no` + debhelper 13 makes `dpkg-deb` run with `--root-owner-group`: the
  whole tree records root:root from a non-root build (verified in `dpkg -c`), so the build
  needs no sudo — the root steps are *install* steps only.
* Suite accounting: the full-suite run collects test modules once at start; this phase edited
  its own new test file while a first suite run was in flight, so that run was stopped and a
  clean one started against the final tree — the number in the delivered note is the final
  tree's.
