# Decisions

> Verbatim split of `../architecture.md` — the original document, preserved unchanged AS OF THE
> 2026-10-07 ORIGINAL and authoritative for intent; later rulings and current-state corrections
> live in the map table in `architecture/README.md`. This file copies: §14 "Decisions (resolved
> 2026-10-02)", including the
> derived consequences, the confirmed lists of 2026-10-03 and 2026-10-05, and the still-open
> item. This remains the authority when other sections disagree.
> "§n" references point to numbered sections of the original; see `README.md` for the map.

## 14. Decisions (resolved 2026-10-02)

The six questions from the previous revision are settled. This table is the authority; where a section above
still disagrees with it, the section is the bug.

| # | Question | Decision | Where it lands in this doc |
|---|---|---|---|
| 1 | Name / CLI | **`nhsd`**, primary executable and entry point. Reserve exactly `--help`, `--version`, `--debug`, `--config`. | §2 CLI surface, §11 P0 |
| 1b | Login in P1? | **No.** | §7 scope, §11 P0 |
| 2 | Python environment | **Project-local `.venv`** at `~/projects/nhs_desktop/.venv`, for development *and* runtime. **Supersedes the earlier "System Python + user-local, no venv" decision — that alternative is not retained.** Rationale: *Debian's externally-managed Python environment makes global/user pip installation inappropriate for a project with PyPI dependencies. A project-local venv provides isolation, reproducibility, and clean dependency management without modifying the OS Python environment.* No `--break-system-packages`, no `pip.conf` override, `.venv/` never committed. | §0 Python environment + bootstrap, §2 version control, §10, §11 P0 |
| 3 | Minimum terminal size | **80×24.** Below it, show a dedicated "terminal too small" state rather than letting the UI break. | §4, §7, §11 P0/P1, §12 |
| 4 | Authentication | **`nhsd` does not own it.** Assume an already-authenticated SSH session; P1 starts directly on the desktop. | §7, §13 (lock screen descoped) |
| 5 | Persistence | **JSON for both config and session state.** Config (`~/.config/nhsd`) = preferences; state (`~/.local/state/nhsd`) = transient desktop state; cache (`~/.cache/nhsd`) = disposable. The three stay separate. | §6, §9, §10, §11 P0 |
| 6 | psutil | **Not a mandatory architectural dependency (decided).** During P2, measure what `/proc` + stdlib reliably provide; retain psutil only if it is materially useful enough to justify it. **RESOLVED 2026-10-04: not added** — measured in `docs/psutil-memo.md`; deps stay `textual` + `rich`. | §10 D, §11 P2 gate |

### Consequences derived from these decisions (recorded above — flag any you disagree with)

Carried over from the previous revision, still true:

1. **JSON has no comments.** Mitigated by: the settings app being the primary editor, `_`-prefixed keys being
   ignored by the validator (a legal place for notes), a shallow `indent=2` shape, and a bad file degrading to
   defaults instead of exiting (§6, §11 P0 gate). If comments matter more than the dependency saving, YAML is
   the one reversal worth reopening — it costs a package, not an architecture.
2. **The 80×24 floor and Textual's test default coincide**: `App.run_test(size=(80, 24))`, so every test
   exercises the minimum supported terminal for free, and `size=(79, 23)` covers the too-small path. Keep as a
   permanent regression pair.
3. **Window default/minimum sizes must be defined relative to 80×24**, not a large dev terminal, or the one
   supported floor becomes unusable. Added to §11 P1.

New, from the `.venv` decision:

4. **Declared runtime dependencies go from three to two: `textual`, `rich`.** `platformdirs` was the third, and
   it was only ever a convenience wrapper over `os.environ` + `pathlib`, so §6 now specifies a ~20-line stdlib
   XDG resolver (with the three env-var edge cases its tests must cover). **This is the one consequence you did
   not state, and it is reversible in one line** — if you would rather keep `platformdirs`, say so and §6/§10
   revert; nothing else in the design depends on it. The instruction "keep the stack to Python 3.13+, Textual,
   Rich" plus a bootstrap that installs exactly those two is what pushed me to drop it.
5. **§0's Textual API claims are now unverified for the environment that matters.** They were measured against
   `~/.local`'s textual 8.2.8, and a fresh venv excludes both system and user site-packages — so pip may resolve
   a different version with a different surface. §0 therefore ends with a four-step post-bootstrap checklist,
   and P0's first component is "run it". Do not let a later model treat §0 as gospel before checking it.
6. **`unittest` is now a choice, not a workaround.** The venv makes `pip install pytest` trivial, so §0 says the
   quiet way to lose the stdlib runner is convenience: stay on `unittest` until a concrete architectural reason
   exists, then record that reason.
7. **Adding a dependency lost all mechanical friction, so the discipline becomes documentary.** §10's review rule
   swapped "how would this even install here?" for "which line of `pyproject.toml` does this justify?", and the
   `docs/psutil-memo.md` artifact in P2's gate is what makes a measured verdict real rather than decorative.
   `psutil` remains deferred (§14 #6) — deferral is now about need, not installability.
8. **Version control has rules**, because `.venv` is the first thing a new contributor creates: `.gitignore` is
   P0's first file and must list `.venv/`; committing an environment is never the answer (§2).
9. **`pip install -e .` is acceptable again** — inside the venv. That reintroduces a bare `nhsd` command in dev,
   which is why the Makefile still calls `.venv/bin/python -m nhsd` explicitly: the two must not disagree about
   which interpreter runs.
10. **The zero-install `PYTHONPATH` loop survives only as a clearly-labelled emergency note** (§0), not as a
    supported workflow.

### Confirmed 2026-10-03 (closing the P0/P1 open items)

The user resolved these; they are now authoritative and **not** to be re-litigated by a later phase:

1. **`ctrl+o` stays** as intentional P1 scaffolding for exercising the window manager by hand until the P3
   launcher exists. It must be described as temporary wherever it is documented, and P3 removes it.
   **Superseded in P2 (2026-10-04):** the real apps arrived, so the scaffolding went with them —
   `ctrl+o` is unbound, `PlaceholderBody` lives in `tests/helpers.py` only, and the window manager is now
   exercised through `ctrl+a`/`ctrl+s`/`ctrl+f`/`ctrl+r`. `tests/test_architecture.py`
   (`test_p1_demo_scaffolding_is_gone`) keeps it from creeping back. The rest of P3 (registry, palette,
   `AppSpec`) still stands.
2. **Window geometry defaults accepted**: default 48×12, minimum 32×8 (`wm/geometry.py`
   `DEFAULT_SIZE`/`MINIMUM_SIZE`). Current P1 defaults, not immutable forever; the geometry *system* is not
   to be redesigned around them.
3. **Taskbar click semantics as implemented** — clicking a button focuses the window, restoring it if it was
   minimised; **clicking the already-active window does nothing**. This is *not* a minimise toggle, which
   supersedes the earlier wording in §4.
4. **Maximise stays unbound.** The state machine exists in the model and manager; no key or mouse gesture is
   to be invented for it. §11's "must ensure default/minimum windows work at 80×24" gate is met.
5. **`--config PATH` replaces the user configuration layer and skips system drop-ins** (no merge) — as
   implemented and documented in the README.
6. **Exact pins confirmed**: `textual==8.2.8`, `rich==15.0.0`.
7. **`--debug` means verbose file logging plus the shell debug marker.** No Textual devtools: `textual-dev`
   is not a dependency and 8.2.8 exposes no devtools API on `App`.
8. **`platformdirs` stays out** as a direct dependency (it is present only because Textual requires it
   transitively), so §14 consequence #4 is confirmed rather than reversed.

### Confirmed 2026-10-05 (closing P3's open items)

Answered while building P3; authoritative for P4+ and not to be re-litigated by a later phase:

1. **`DesktopContext.post_exit(message, **params)` is a notification route, not an exit.** The user
   picked that reading on 2026-10-05 when asked, because §3 defines it nowhere else and its shape mirrors
   `App.notify(message, title=…, severity=…)`. The odd name is kept deliberately (renaming it would make
   the §3 sketch and the code disagree). It hands the message to `NotifyService`, which bounds it and
   stores it in history, and lets the shell bridge it to `App.notify` (§5) — it never calls `App.exit`.
2. **`AppSpec` ships no per-app geometry.** §3's `min_size: (20, 6)` literal contradicts §14's confirmed
   32×8 minimum; §14 wins, so the fields are `Optional` and mean "the WM decides" when `None`. No P3 app
   needs a floor below 32×8, so none restates one — `tests/test_registry.py` asserts that, and
   `SpecGeometryTest` proves the override mechanism works for whichever phase does need it.
3. **`AppSpec.workspace` is an `int`** (matching §4's workspace model, not §3's `str`), and is declaration
   only in P3: workspaces and pinning are P7's.
4. **The palette has exactly one provider: `AppCommandProvider`.** Recorded as a P3 consequence rather
   than a user decision, and reversible in one line. Textual's `SystemCommandsProvider` is dropped by
   overriding `App.COMMANDS`, because its entries advertise things P3 does not have: `Theme` (P6 theming)
   and `Keys` (Textual's `HelpPanel`, which this desktop replaced with `widgets/keyhelp.py` in P1). A
   launcher that lists a half-working theme switcher is worse than one that lists the apps. If P6 wants
   its palette entry back it can add the provider there — it will then bring `Quit`, which must be
   reconciled with §7's "logout means exit nhsd" path rather than bypassing it.

---

### Still open

- **`/etc/xdg/nhsd` vs `/etc/nhsd` for the system drop-in.** The spec (and the §6 resolver) gives
  `/etc/xdg/nhsd`. If a Debian package would prefer `/etc/nhsd`, that is a packaging decision needing an
  explicit `XDG_CONFIG_DIRS` — decide in P8, not now.

