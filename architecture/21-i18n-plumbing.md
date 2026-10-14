# P21 — i18n extraction plumbing *(future)*

> **Status: proposed (2026-10-08).** Future-phase plan — one of the smaller phases the original
> roadmap P8+ was reorganised into (mapping in `development-notes.md`). Unlike `00`–`07`, this
> is a plan, not a record: when the phase ships, append a delivered-note + implementation
> addendum here (the §11/§0 convention) and a `CHANGELOG.md` line. `§n` references point to the
> original document, kept outside the repo at `~/projects/architecture.md`; see `README.md`.

**Provenance:** §13 "i18n of the whole UI (`gettext` structure can be laid down cheaply early,
translations later — **do the extraction plumbing, not the 12 languages**)". §10 already lists
`gettext` and `locale` as aggressive-stdlib tools.

## Objective

Put the *mechanism* for translatable strings in place — markers, domain, lookup path — so a
translation can later be pure data with zero code change, and so an English user notices
**nothing at all**.

## Scope

- `util/i18n.py` (or equivalent small home): stdlib `gettext` helpers — `_()`, `ngettext()` —
  bound to the `nhsd` domain, resolved against locale dirs via §6's XDG rules (system
  `XDG_DATA_DIRS` share + user dir), with `gettext.NullTranslations` as the **default**, not an
  error state (no catalogues installed ⇒ identical behaviour).
- Mark strings at the defined surfaces only: binding descriptions and key-help, panel/taskbar
  labels, settings rows, dialog text, notification titles/severity names, about/dashboard labels.
  **Dynamic data is never marked** (paths, hostnames, argv — §9's escape-before-display order
  stays: translate templates, escape data).
- Extraction procedure **documented, not industrialised**: the recipe (stdlib `pygettext`-style
  run producing a `.pot`, and how a translator turns one `.po`→`.mo`) recorded in this file's
  delivered-note and the README — explicitly *no build system*, no Makefile contract change, no
  committed `.po` files beyond what a test fixture needs.
- Lazy domain init so startup import cost stays inside §8's shallow-import budget (measured).

## Components / files likely involved

`util/i18n.py`, mechanical wraps across `shell/`, `widgets/keyhelp.py`, `apps/settings/view.py`,
`apps/about/view.py`, `widgets/dialog.py`, the newer surfaces P13/P17/P19/P20 added, `tests/`.

## Prerequisites

Run **after the feature phases P13–P20** have settled their string surfaces — the original said
"cheaply early", but P8+ moved fast and re-marking churn is exactly what this ordering avoids;
the plumbing then covers a frozen string set once. (Ordering choice, recorded in the
roadmap-reorganisation mapping in `development-notes.md`.) No technical dependency on any
future phase otherwise.

## Explicit non-goals

- **No translations shipped. No language picker UI beyond respecting documented env vars**
  (`LANGUAGE`/`LC_MESSAGES` behaviour stated). Not 12 languages (§13 says so in words).
- No ICU, no RTL, no plural frameworks beyond `ngettext`, no per-app CSS/wallpaper (§13 parked).
- No new dependency, no codegen pipeline, no documentation build tooling.

## Acceptance gate

1. **Identity gate:** with no catalogues present the entire existing suite passes **unmodified**
   (a control test proves the NullTranslations path; any edited old test is a phase bug).
2. A test-built fixture `.mo` flips a marked subset (key-help, settings labels) — proves the
   end-to-end path; a grep-style architecture test proves no dynamic-data variable passes
   through `_()`.
3. Startup measured against the recorded P0-era import budget (within noise; §8); memory delta of
   domain load recorded.
4. Dependency/layering/architecture tests green; CHANGELOG line; README carries the translator
   recipe (docs only).

## Testing / validation expectations

`unittest` with temp locale dirs; the identity gate is the primary test; over-marking guard via
#2's negative check.

## Read before implementing

`future-expansion.md` (§13 wording verbatim), `dependencies.md` (§10: gettext is *the* stdlib
answer), `06-editor-settings-theme.md` (settings string surfaces), `performance.md` (§8 startup).

## Relationship to other phases

Near-last on purpose (string-set stability). P22's packaging can then ship the `.pot` artifact
with the package; nothing depends on this except hygiene.

---

> **P21 delivered 2026-10-13.** The phase shipped exactly its own words: markers and mechanism,
> zero shipped translations, and an English user noticing nothing — the final full-suite run is
> **1603 tests, the only 2 failures being the P6/P12 5 MB p95 gates that fail identically on the
> *unmodified* tree under full-suite load and pass in isolation** (re-verified: 3 tests, OK, 32 s
> on an idle box — the behaviour `architecture/20` records for P20's own runs); every original
> test file is untouched. What shipped: `nhsd/util/i18n.py` (stdlib `gettext`,
> the `nhsd` domain, `NullTranslations` as the default, XDG locale dirs with user-before-system
> precedence, the C/POSIX fast path, and lazy domain init), `_()`/`ngettext()` marks at the
> defined surfaces across the shell, the widgets, and the named app surfaces P4–P20 built
> (enumerated below), the negative architecture guard (`tests/test_architecture.py::I18nMarkingTest`,
> AST-based, with its own breach-shape probes), and 37 catalogue/identity/resolution/render
> tests (`tests/test_i18n.py`) including a stdlib-built `.mo` proven end-to-end in a *fresh
> interpreter* against the real `KeyHelpScreen`. The identity gate is the headline: **no existing
> assertion was edited**, and the marked strings are byte-for-byte the pre-P21 text (§8's
> diff-before-update semantics, the taskbar hint-line pin, the notification-shape tests, the
> `--version` smoke — all stand). The extraction/translation recipe is documentation (README,
> "Translating the interface"); no build system, no `.po`/`.mo` in the repo, `pyproject` still
> declares exactly two dependencies. Deliberately unmarked: the CLI's `--help`/`--version` output,
> `services/` diagnostic prose (session/config/theme/file/apt error texts that echo machine
> values), XDG/settings-key names, dpkg/apt field vocabulary, DataTable column headers (they
> *are* column keys), widget ids, glyphs, and the metric unit formatters — reasons in the
> addendum. Known limits recorded there: word order through `{slot}` templates with translated
> fragments, and import-time mark resolution (correct for a launched desktop, documented).

## P21 implementation addendum (verified in `.venv`, 2026-10-13)

### The helper and its API

- **Home:** `nhsd/util/i18n.py`; stdlib only (`gettext`, `os`, `struct` — `struct` solely to
  name the corrupt-catalogue exception type; `nhsd.util.paths.home_dir` is imported *inside*
  one function so importing the helper touches no other project module). §10's dependency test
  sees nothing new; a new guard pins the module's import set.
- **API:** `_()` (singular) and `ngettext()` (the count is passed separately, never as a key);
  `DOMAIN = "nhsd"`; `locale_dirs()` (computed fresh per call — env may differ between resets);
  `reset_domain()` clears the one-shot cache and returns the freshly resolved domain (tests and
  the documented local-experiment flow; production never calls it).
- **Default = identity:** with no catalogue found, the domain is `gettext.NullTranslations` —
  strictly `type(...) is NullTranslations`, which the tests assert *strictly* because
  `GNUTranslations` subclasses it (`isinstance` alone would prove nothing — a trap the first
  test round caught).
- **Lazy:** importing the helper loads no catalogue and touches no filesystem. The first lookup
  resolves; the cache holds one object per process.

### Catalogue resolution — the layout §6 implies

Locale roots, in search order: **`$XDG_DATA_HOME` (else `$HOME/.local/share`) + `/locale`
first**, then each absolute entry of `$XDG_DATA_DIRS` (invalid/relative entries ignored per
§6's rule; unset ⇒ the XDG spec default `/usr/local/share:/usr/share`) + `/locale`. Inside each
root, gettext's standard layout: `<root>/<language>/LC_MESSAGES/nhsd.mo`. Two decisions recorded
because §6's resolver normally appends `/nhsd`: catalogues are **read-only inputs** the domain
name already namespaces, and this is the *standard* path a Debian package drops files into with
no patch (P22's shape) — `~/.local/share/locale/…` is likewise where user-installed locales go.
An unset `$HOME` falls back to the passwd entry exactly like `paths.home_dir()` (the spec's
own rule, reused, not re-implemented).

### Language selection — Python's actual behaviour, inherited

The environment chain is CPython's, not a re-invention: the first set of `LANGUAGE`
(colon-separated priority list), `LC_ALL`, `LC_MESSAGES`, `LANG` supplies the requested
languages; gettext expands aliases (a `fr_FR` request reaches an `fr` catalogue;
`C`/POSIX **never loads anything** — `gettext.find` breaks at `"C"`). P21 adds exactly one
behaviour: a fast path that returns `NullTranslations` *without* importing `locale` or probing
the filesystem when the request resolves only to `C`/`POSIX`/unset — the startup case. A
corrupt or unreadable `.mo` (bad magic → `OSError`, truncation → `struct.error`) skips that
root and tries the next, and a fully unreadable set leaves the identity domain — NHSD starts
regardless (asserted by a test that boots `import nhsd.app` against a garbage catalogue).
One isolation caveat, tested as a precondition: Debian's patched `gettext.find` also probes
`/usr/share/locale-langpack` — outside XDG control, but it can only ever contain *packaged*
domains, and P21 ships none, so the `nhsd.mo` there is asserted absent.

### Import-time vs call-time marks (measured, accepted)

`Binding(...)` descriptions, `KEY_HELP`, `SESSION_CHOICES`, settings tags, dialog default hints —
class/module-level — resolve once, at **first import**, against the launched process's
environment. That is the real desktop's lifecycle (locale is fixed at start), it is what every
gettext-based Python GUI does, and it is why the fixture's headline proof runs in a **fresh
interpreter** (env + `.mo` set before Python starts, the real `KeyHelpScreen` rendered headless).
Marks inside method/render bodies (`_status_text`, notification templates, the tray's severity
name — deliberately a call-time function, not a frozen dict) re-resolve per call, which is what
the in-process tests drive via `reset_domain()`.

### What is marked

- **Bindings & key-help:** every desktop/screen/dialog/tray/app binding *description*
  (`workspace.py`, `app.py`, dialogs, tray, Files, Search, Packages, Editor, Terminal), all 37
  `KEY_HELP` descriptions, the overlay's own title/footer strings. The *key* columns
  (`"ctrl+p"`, `"alt+1"`, `"drag title bar"`) stay verbatim — they are binding identifiers the
  architecture tests verify literally.
- **Panel / workspace / taskbar:** metric labels (`load`/`mem`/`cpu` templates), the `host`
  fallback, the hint line, `ws n/m`, `cfg:`, `debug`, `session` (the `⏻` glyph stays), the
  workspace's session-menu option labels, quit-veto dialog text, run-command prompt texts.
- **Settings (the surface §6 names):** window title, the note line, apply-later tags
  (`live`/`new window`/`new launch`/`restart`), `on`/`off` option labels, capability display
  words, the status template, prompt hints and validation *message templates* (the typed text,
  reprs, settings keys and choices stay slots). The row labels and section headers are **settings
  keys** — deliberately unmarked, §6's data.
- **Dialogs:** the three dialog screens' binding labels (`Yes`/`No`/`Cancel`/`Pick`/`OK`) and
  default hints, plus every call-site title/message/hint across shell and apps (trash/rename/
  overwrite/copy-move confirmations, the session and power menus, editor save/open dialogs).
  `ConfirmScreen`'s pure-path question lines (`shown → trash`) stay data — there is no prose left.
- **Notifications:** every notification *title* (`Tiling`, `Session`, `Applications`,
  `Clipboard`, `Theme`, `Files`, `Search`, `Search roots`, `Search index`, `Open`, `Open with`,
  `Gone`, `Trashed`, `Not deleted`, `Not changed`, `Refused`, `Busy`, `Save`, `Packages`,
  `Editor`, `Configuration`, …), the fixed bodies, and template bodies with the dynamic part as
  a slot (`{name} moved to the trash`); the tray's severity *names* (`info`/`warning`/`error`,
  resolved at render — the service's enum values and `App.notify`'s severity API words stay
  machine-facing).
- **About & Dashboard:** the report's section headings and fixed prose lines, the capability-row
  labels/notes/values (env-var names `TERM`/`COLORTERM` and the `SGR (kmous=…)` technical value
  excluded), dashboard tile labels + window title. `child:`/`hook raised` audit lines marked as
  templates with the record title as data.
- **The newer surfaces the task names:** *search* (titles, hints, freshness phrases, the
  `N match/matches` line via `ngettext`, empty states, dialogs, notifications), *file
  operations* (P14: copy/move/rename/overwrite dialogs and their result notifications, the
  `(truncated)`/`(unreadable)`/`(no sub-folders)` labels; the count-glued `N file(s)` became
  `ngettext`), *package management* (P17: safety statements, key hint, statuses, the composed-
  command refusals — apt/dpkg field names, statuses, name-range labels and the composed
  `sudo apt …` text itself stay verbatim; the confirm/refusal *templates* in `services/apt.py`
  are marked with the command as a slot), *editor search/replace* (P18: prompts, choice labels,
  the `Replaced N occurrence(s)` via `ngettext`, note fragments), *tiling* (P20: key-help lines,
  binding descriptions, the capacity notification template with both reason fragments).
- **Process output & app titles:** `X output` composition, `N more lines not shown`,
  `(stdin is closed…)`, every app `window_title` (which is also the palette label — one msgid
  serves both, and the palette matches against the translated label, which is what users type).

### Deliberately unmarked (the over-marking guard's boundary)

CLI output (`__main__.py` help/version text — the flags and version lines are the external
interface); `settings.py` validator warnings, `services/session.py` warnings, theme/config/
files/search service problem texts — diagnostics embedding JSON key names, OS `strerror`,
exception class names and file paths (they reach notifications as *data*; titles marked);
`AppSpec.category` (registry vocabulary that doubles as data); discovered-app palette ids
(`"system app · <desktop-id>"` — the id is what must stay visible); DataTable column headers
across Files/Search/Packages (they *are* the column/sort keys — marking would alter widget
internals); glyphs and markers (`●` `○` `▲` `→` `×`, the dirty dot), unit spellings
(`human_bytes`, `d/h/m`, `%`, `ms`, `B`, `256`); the terminal's `TERM=… COLORTERM=…` claim lines;
`SUB_TITLE = "P8 desktop"` (a phase marker P23 may want to retire); and every internal id,
action string, settings key, cache key and timer/worker name — none were touched.

### Escape-before-display, verified

Templates carry `{braces}` and receive escaped/`fit`/`strip_control`-ed data *after* `_()` —
the settings status line, tray rows (translated severity name; `[b]` in titles still inert),
power confirmations (hostname slot), clipboard reports (byte counts pre-formatted with `,`),
apt outcomes (the command itself inert text). Tests assert the hostile-path case end-to-end:
a path with `[b]`, `%s` and `{}` survives translation + `.format` byte-for-byte and stays
Rich-inert.

### Startup and memory, measured (procedure + numbers)

**Procedure, and a limitation stated up front.** §8's named instrument is `python -X
importtime` for startup, so that is the procedure: five runs of `.venv/bin/python -X importtime
-c "import nhsd.app"` on an idle box, reading the per-module cumulative costs out of the profile.
`performance.md` §8 carries **no recorded P0-era import *ms* figure** — its budget is
qualitative ("keep the import graph shallow because Textual itself is not small") plus the §12
milestone number ("total RSS < ~120 MB after 10 open/close cycles"). So there is no absolute
pre-P21 import time to be "within noise" of; what is reported is P21's *marginal* import cost
(the only thing P21 changed in the graph) and the memory against §12's real budget. Claiming a
strict before/after equivalence against a number that was never recorded would be false.

* `import nhsd.app` cumulative: median **566 ms** (range 564.2–566.7 ms across five runs).
  The P21 addition is `nhsd.util.i18n` cum **~2.0 ms**, of which `gettext` self is ~1.5 ms —
  nothing else in the graph imported `gettext` (verified: `textual.app` alone pulls in
  `struct`/`locale` but not `gettext`). `struct` is already Textual's. So P21 grows the graph by
  **one stdlib module (`gettext`) + a 90-line file ≈ 2 ms of ~566 ms (0.35%)**, inside the
  run-to-run spread.
* First lookup (domain resolution): the **identity fast path is ~5 µs** (median of 21; LANG
  unset or `C`/`POSIX`); the **filesystem-scan path is ~134 µs** (the real box's
  `LANG=en_AU.UTF-8`, three `os.path.exists` per root, nothing found ⇒ `NullTranslations`).
  Loading a **200-entry catalogue** resolves in **~64 µs** median. Cached `_()` steady state:
  1000 lookups in 0.45 ms (~0.45 µs each). All invisible against the 566 ms boot.
* Memory: `VmRSS` around the identity domain load and around a 200-entry catalogue load are
  **identical (both +2,816 KiB** — that step is one-time import/`stat` infrastructure, not the
  catalogue); a real catalogue's parse adds nothing measurable at that granularity. Full
  `import nhsd.app` RSS is **37.6 MiB**, well inside §12's 120 MB budget, unchanged by P21.
* Smoke: `--version` prints `nhsd 0.0.0` and `--help` still work unchanged with i18n in place;
  the `python -c "import nhsd.app"` P0-gate check stays clean, and importing the helper loads no
  catalogue (asserted in a fresh interpreter by `test_helper_import_loads_no_catalogue_...`).

### Tests and gates

- `tests/test_i18n.py` — 37 tests: lazy-import control (fresh interpreter: nothing resolved, no
  `locale` import), identity for `_()`/`ngettext()` incl. the strict `NullTranslations` check,
  the C-locale never-loads rule, corrupt/empty/truncated/wrong-magic fallbacks (+ corrupt-user-
  does-not-hide-healthy-system), singular/plural catalogue translation, per-string fall-through
  for partial catalogues, the full XDG/locale precedence matrix (user > system1 > system2,
  `LANGUAGE` priority list, `LC_ALL` > `LC_MESSAGES` > `LANG`, alias expansion, relative-entry
  rejection, spec defaults under `$HOME`), host-isolation assertions, dynamic-data safety (the
  four above), rendered-surface tests under a live catalogue (Settings view ids/keys/schema
  names unchanged while the option label translates; tray severity), and the fresh-interpreter
  end-to-end (import-time marks translated + the real `KeyHelpScreen` rendered headless, keys
  intact).
- `tests/test_architecture.py::I18nMarkingTest` — the negative check: AST walk pinning that every
  `_()`/`ngettext()` lookup key is a string literal (JoinedStr/Name/Call/Subscript/concat all
  offend), with nine breach-shape probes and eight clean-shape controls proving the detector
  fires and does not whine; no `.po`/`.mo` ships; the helper's import set is pinned; util purity
  extended to `util/i18n.py`. Documented limits: per-file and syntactic — blind to aliases
  (`mark = _`), to a name bound elsewhere (`t = path; _(t)`), and to `_()` shadowing; the
  runtime tests carry the representative shapes.
- The §11 gate files run **unmodified**: nothing asserted was edited. The only pre-existing test
  file touched is `tests/test_architecture.py`, purely *additively* (new class + one file added
  to the util-purity tuple). Post-edit module re-runs: `test_packages`/`test_apt`/`test_i18n`/
  `I18nMarkingTest` (157 OK), `test_applications`/`_palette`/`test_packagesperf` (93 OK).
  The authoritative final-tree full run on an idle box: **1603 tests, 3841.8 s, the only 2
  failures `test_editor.LargeFileTest` (p95 580 ms) and `test_editor.SearchReplacePerfTest`
  (p95 531 ms)** — both against Textual's 500 ms boundary, both failing identically on the
  pre-P21 tree's full run (1561/3725 s/those same two), both OK in isolation (31 s, idle box).
  The extraction recipe itself was executed: the corrected `find | xargs pygettext3.13` run
  yields **476 `_()` msgid entries** (plus the header) and zero warnings on this tree, and the
  README's `po2mo.py` was
  extracted verbatim from the README, compiled, and loaded back through `gettext` (plurals
  included) before its text was frozen here.

### Known limits (recorded, not hidden)

Word order: `{slot}` templates with already-translated fragments (the Copy/Move verbs inside
sentences, the applies tag in the settings prompt, the tiling reason in its notice) cannot be
reordered freely by a translator — future translations may want whole-sentence msgids there;
the plural cases that matter are `ngettext` (search matches, packages/files/editor counts).
`ngettext` plural rules come from the catalogue header (Germanic default otherwise) — beyond
that is §13's parked "plural frameworks". The locale env is read once per process — changing
`LANGUAGE` needs a restart (standard gettext behaviour). `human_bytes`-style unit spellings
stay English-until-somebody-needs-them. The session menu's process window title is the
lower-cased menu label (`label.lower()` — English idiom, odd in some languages; P23 hygiene).
RTL/ICU stay §13-parked. The file-browser visibility issue, Start button and the rest of the
P23 list were not touched — nothing P21 changed surfaced any of them.
