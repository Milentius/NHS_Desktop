# AI integration — working note (Phase A: word-level spellcheck)

> Status: **Phase A implemented (2026-11-29); controls re-homed 2026-11-30.** hunspell 1.7.2 was
> installed on the box (with `en_AU`/`en_GB`/`en_US` dictionaries in `/usr/share/hunspell`) after
> the blocked design pass recorded below, the design was approved, and it shipped — with the
> deviations and measured findings in **§0** below. The following day the two settings moved from
> the AI category to the **Editor** category with a migration path: see **§0b**, which is the
> current truth for key names and panel placement. The original inspection sections (§§1–7)
> remain as the design record; where they and §0/§0b disagree, those record what the code does.
>
> The architecture docs (`architecture/`) remain the source of truth; this is the
> working note, not a spec.

---

## 0. Phase A implementation record (2026-11-29)

### What ships

* `nhsd/services/spellcheck.py` (new service, no process contact): dictionary discovery
  (`/usr/share/hunspell`, `/usr/share/myspell`, `…/myspell/dicts` — `.dic` files, sorted,
  deduped), the `auto` language resolution policy (prefer `en_AU > en_GB > en_US`, else first
  discovered), the two fixed argv builders, tmpfs snapshot write/remove, and the pure output
  parsers. It never spawns — the launcher does (§5's one-parent rule; no launcher change was
  needed, contrary to the option-C contingency in §3).
* `AiSettings` in `nhsd/settings.py`: `spellcheck_enabled: bool = True`,
  `spellcheck_language: str = "auto"`; registered in `Config`/`SECTIONS`; `validate()` checks
  the language *shape* only ("auto" or a dictionary-shaped token; else reset with a warning),
  exactly the §6 `theme.name` split. The shape predicate is deliberately duplicated between
  the schema and the service and **pinned equal** by `tests/test_settings.py::AiSectionTest`
  (the `LAYOUT_MODES` precedent), because the schema must not import services and the service
  must not import the schema.
* The Control Panel `ai` category converted: one *Spelling* group with the two real rows
  (bool flips in place; the dictionary **cycles** over `("auto",) + discovered` — passed into
  `build_rows` as `spell_languages`, the `theme_names` mechanism verbatim), plus info lines
  that now state honestly which AI surfaces remain unwired. Apply path untouched:
  `build_rows → validate → _apply → ConfigService.save → config.changed`.
* `EditorTextArea`: the `get_line()` override (straight red underline spans),
  `nhsd_set_spell_spans()` (store + `_line_cache.clear()` + `refresh()` — §2's cache caveat,
  confirmed live: the memo key excludes external style state, so clearing is required), and
  `nhsd_spell_span_at()` for the cursor hit-test. Three files, unchanged count (§2 cap held).
* `EditorView`: debounced (0.30 s) one-shot check per buffer revision through
  `desktop.launcher.launch()`; results gated on the revision counter before painting;
  `SPELL_MAX_CHARS = 512 KiB` cap; `SPELL_TIMEOUT_SECONDS = 3.0` kill; `config.changed`
  subscription (enable/disable and dictionary land in an *open* window, no restart); one-note
  degradation latches; `f8` → `ChoiceScreen` suggestions → replace through the same edit door
  as typing. No new signals, no session fields, no desktop-level bindings (`f8` is a
  per-view binding on the editor window only, like the IDE's own `f8`; discoverability:
  it is on the hint line, the README table and the panel's info lines).

### The measured findings that changed the design

1. **`hunspell -a` cannot be read through the batch path at all** — not just "prefer -l":
   `launch()` captures stdout into `deque(maxlen=500)` (`launcher.output_lines`, clamp ≤ 5000),
   and the `-a` protocol prints **one line per word** (`*` for correct words included). A
   3 KB paragraph already overflows the ring and the loss is *silent head-truncation*, which
   would have corrupted line-position mapping. `hunspell -l` (flagged words only) fixes it: the
   ring holds the results of realistically-sized documents, and when truncation does happen the
   `Launch.dropped` counter makes it visible ("spellcheck report truncated"). **This invalidated
   the one premise of §3's option A as written; the decision to keep one-shot `launch()` stands,
   the flag changed from `-a` to `-l`.**
2. **Byte-vs-character offsets are locale-dependent — and the design sidesteps them entirely.**
   Measured, same line `Thé quik café jumpd`, hunspell 1.7.2:
   * `LANG=C`, no encoding flags: splits words at byte boundaries (`café` → `caf` flagged) and
     reports byte offsets (`quik` at 5);
   * `LANG=C` **with `-i utf8`**: correct UTF-8 tokenisation, `quik` at 4 — *character* offsets;
   * `LANG=en_AU.UTF-8` (no flags): identical to `-i utf8`.
   nhsd inherits whatever (usually C) locale the SSH session has, and decision 1 forbids trusting
   it. Every spawn passes `-i utf8` explicitly (note the *lower-case* name — `-i UTF-8` errors
   `Can't open UTF-8.`; the installed alias table resolves `utf8`). Beyond the flag, positions
   never use hunspell's numbers at all: `-l` returns **words**, and `flag_spans` computes spans
   from an exact-text token scan of the buffer (`\w+(?:['’]\w+)*`). Tokeniser disagreements then
   fail safe in both directions (a missed underline, never a misplaced one), and the
   byte-character trap disappears instead of being converted around. The one place offsets are
   read is the suggestion path (`-a` on a **single word** file: offset always 0, one `&` line,
   four output lines).
3. **Exit codes**: `-l` exits 0 for clean, dirty *and* empty files; a missing dictionary exits 1
   with `Can't open affix or dictionary files for dictionary named "…"`. The editor treats
   non-zero/`FAILED` as the one-note degradation, and since `-d` only ever receives a discovered
   name (decision 1, `resolve_language`), the rc-1 path is reachable only via a race (dictionary
   uninstalled while the window is open) — handled, not ignored.
4. **Suggestion artefacts**: real `-a` output for `quik` includes the place name `Luik`; for
   `jumpd` → `jump d`; for `teh` → `t eh`, `Neh`. `parse_suggestions` drops: any suggestion
   containing whitespace, the word itself (casefolded), duplicates, and — when the misspelled
   word is all-lower — capitalised candidates. A capitalised slip (`Quik`) still gets
   `Quick`. Cap 8, hunspell's ranking order kept.
5. **tmpfs**: `/tmp` is tmpfs on this box (verified), but the rule is decided at run time from
   `/proc/mounts` (longest-prefix mount match — a plain file read; no `findmnt` spawn, the AST
   guard forbids it): `/tmp` when tmpfs, else `/dev/shm`; neither → no spawn, one note. Snapshots
   are `mkstemp` (0600) and removed in the worker's `finally` on every path including
   cancellation.
6. **Process lifecycle, confirmed the hard way**: the worker awaits the child through the
   service's public `await_exit(launch, timeout=…)` (the shielded, bounded `Launch.watch` door),
   kills through `launcher.kill()` (group kill via `start_new_session`), and its `finally`
   re-runs a *shielded* kill so a cancelled worker (window closed, newer check superseding)
   still stops its child. Desktop quit is covered by the launcher's existing
   `shutdown`/`shutdown_now` sweep and `PR_SET_PDEATHSIG` — nothing added, matching how terminal
   children are owned. The no-survivor claim is tested with a real stalled binary that sleeps
   60 s: after `close_window`, the pid is gone (`os.kill(pid, 0)` → `ProcessLookupError`).
   **Incidental discovery while hunting that test's once-per-heavy-load flake: the launcher
   publishes the `Launch` record as `RUNNING` *before* its `create_subprocess_exec` await
   completes — so `launch.alive` is briefly true with `launch.pid is None` (the field's declared
   shape is `Optional`). Any consumer that signals or tracks a child by pid must gate on `pid`,
   not on `alive`. Worth remembering for the next phase's resident process, too.**

### Deviations from the approved Phase A design (and why)

* **`-a` → `-l` for the live check** (finding 1 above) — forced by the 500-line ring; suggested
  still come from a one-word `-a` run on request, exactly as §3's option A described, just with
  the bulk protocol swapped.
* **`flag_spans` scans words itself instead of trusting offsets** (finding 2) — the design doc
  assumed offset use; the locale measurement made avoiding offsets the strictly safer choice.
* **Caps/numbers fixed**: 512 KiB / 0.30 s / 3.0 s / 8 suggestions — §5 left them open; rationale
  is in the constants' comments (measured: 20 MB all-wrong file in ~5.8 s ⇒ ≤ ~0.15 s worst-case
  at the cap on this box, and the real prose far faster).
* **The `auto` preference list** (`en_AU > en_GB > en_US`, then first discovered) — §4 assumed
  auto-configuration would come from hunspell itself; decision 1 forbids that (C-locale SSH
  children default to en_US silently), so "auto" resolves *here*, only ever to a dictionary
  file seen on disk.
* Everything else — the `get_line()` seam, the one-shot batch `launch()`, no launcher change, the
  AI category conversion, `config.changed` live-toggle, `f8`, the tmpfs rule — shipped as designed.

### What the tests prove (files: `tests/test_spellcheck.py`, `tests/test_settings.py`, `tests/test_settings_app.py`)

Real hunspell processes (skip marker only where the optional Recommends is genuinely absent;
**zero skips on this box**): the `-l` round trip through the real `LauncherService` (exit 0,
exact flag set, `dropped == 0`); the C-locale `-i utf8` contract (`café` whole, never `caf`);
the suggestion round trip (`the` offered, `t eh`/`Neh` never); missing-dictionary exit 1; and
the editor through the real desktop: live underline + clean words untouched + styled spans in
the rendered `Text`, multibyte before misspelling lands on exact characters, one in-flight child
per buffer under rapid typing, closing the window kills the stalled child and removes the
snapshot, a stalled child cannot block typing/repaints (the timeout degrades it), missing binary
→ *one* attempt then silence, no dictionaries → no spawn at all, stale configured dictionary →
fallback with a note, empty and oversized documents spawn nothing, `f8` dialog offers filtered
suggestions and replaces the word through the real edit path, and the off-switch clears spans on
the mounted view through the real `save() → config.changed` route, then re-on re-flags.

---

## 0b. Relocation record (2026-11-30): spellcheck moves from the AI category to Editor

**Why.** Word-level spellcheck is dictionary-based — hunspell, not a model, not a provider, no
network. It sat in the AI tab only because Phase A was that category's first feature. §2 defines
`editor`/`ide` as *per-application defaults read by their windows*, which is exactly what the
spelling pair is; the architecture therefore puts it in **Editor**. The move also clears the AI
tab for the real provider/model/connection settings that come next. No behaviour changed: same
defaults (on / `auto`), same live `config.changed` apply, same discovered-dictionary options,
same `f8`, same worker/debounce/render — only the section and the key names moved.

**New keys** (`EditorSettings`, renamed to read in context):

| old (`ai` section) | new (`editor` section) | default |
|---|---|---|
| `ai.spellcheck_enabled` | `editor.spellcheck` | `True` |
| `ai.spellcheck_language` | `editor.spellcheck_dictionary` | `"auto"` |

The section's `spellcheck_enabled`→`spellcheck` rename drops the now-redundant suffix (it is
obviously the editor's spelling toggle inside the Editor category); the dictionary key keeps its
full name for clarity alongside `soft_wrap`/`foreground`.

**Section removal + migration.** `AiSettings` is deleted from `settings.py`, `Config`, and
`SECTIONS` entirely — the AI category carries no settings again, so there is no section. A user
who already saved during the Phase A window may have `ai.spellcheck_enabled`/`ai.spellcheck_language`
in `~/.config/nhsd/config.json`. Silently reverting those to default is a bug, so **`validate()`
migrates them**: `_migrate_legacy_spellcheck(raw, warnings)` runs on the raw mapping *before* the
deep-merge (so it can tell a user-set value from a default), copies rather than mutates, and
rewrites each present legacy key into the `editor` block under the new name. Precedence: a
new-spelling `editor` key in the same file wins (the panel writes only the new names since the
move, so the new key is the user's latest word); the legacy line then reports itself
`"superseded … (ignored)"`. Every action is reported through the ordinary boot-warning channel:
`"ai.spellcheck_enabled: moved to editor.spellcheck (spellcheck settings changed section)"`. An
`ai` block that still holds other (non-legacy) entries is left in place so the normal
unknown-key warning still fires on it; one emptied by the move is dropped so a clean migrate is
warning-silent beyond the two move notes. `overrides_of` then persists only the new keys on the
next save, so the user file self-heals.

**AI category after the move.** It reverts to a declared reserve: `groups=()`, `renders=()`,
non-empty `placeholder` — but not the *old* placeholder text. The pane now says where the spelling
controls went ("Spelling settings moved to the Editor category — dictionary checks are not AI.")
and lists what still genuinely awaits (providers, models, connection). It is honest about being
emptied, rather than pretending the Phase A controls are still there.

**Test-count note (the "≈1905" check).** Net new tests: `tests/test_settings.py` replaces the five
`AiSectionTest` methods with eleven `EditorSpellcheckTest` methods (the six old ones plus five new
migration tests: values migrate, new-wins precedence, other-editor-fields-untouched, unrelated-ai-
keys-still-unknown, caller-dict-not-mutated, and legacy-bool-garbage-degrades — several old tests
split into finer cases). `tests/test_settings_app.py`: the AI-placeholder assertion becomes a
"no settings but still points at Editor" assertion (one test, same name count) and gains one new
desktop test (`test_the_editor_category_carries_the_moved_spelling_rows`) proving the pair edits and
persists from the Editor pane through the one apply path. So the suite grows by seven tests
over the 1905 baseline (1 912 confirmed) — expected drift from migration coverage, not a
behaviour change.

---

## 1. What was verified on the box *(historical: pre-install audit, 2026-11-29 morning)*

| Check | Command | Result |
|---|---|---|
| hunspell/myspell/aspell/ispell binary | `command -v …` | none *(since installed: hunspell 1.7.2)* |
| hunspell dictionaries | `ls /usr/share/hunspell`, `/usr/share/myspell` | absent *(since: en_AU/en_GB/en_US)* |
| any wordlist on disk | `find / -name '*.dic' -o -name '*.aff'` | none |
| shared lib | `find / -name 'libhunspell*'` | none |
| Python binding in venv | `ls .venv/.../site-packages \| grep -i spell` | none *(still none — correct: no pip spell library)* |

Per the brief: **do not apt-install** and **do not** bundle a wordlist into the
repo (same history-hygiene rule as `.venv` and `debian/vendor/`). Any future
hunspell dependency is declared the way `tmux` already is — see `debian/control`
(`Recommends: tmux`): hunspell + the dictionaries ship as system packages,
never as a pip requirement (the declared runtime deps stay exactly `textual`,
`rich` per §10).

---

## 2. How the editor renders text (the "hard part") — and it is not hard

The editor does **not** own a text widget. It wraps Textual 8.2.8's `TextArea`:

- `nhsd/apps/editor/__init__.py` — identity + `SPEC` + `create(desktop)`
  (factory signature is fixed to `factory(context)` — do not widen it).
- `nhsd/apps/editor/text_area.py` — `EditorTextArea(TextArea)`. It only swaps
  two of Textual's per-line O(document) hot paths for caches
  (`_CachedSizeDocument`, `_CachedHeightWrapped`) via `__class__` upgrade in
  `_set_document`, guarded by `type(...) is` so a fixed future Textual makes the
  adapter a no-op. Plus §11 P18 literal search as **pure functions over the
  line store** (`find_forward`/`find_backward`/`plan_replacements`) — they read
  `document.lines` / `get_line`, never the whole-document `text` join.
- `nhsd/apps/editor/view.py` — `EditorView(Vertical)`: the window, dirty flag,
  atomic save, close decision, search/replace/goto, session state, status line.

**Per-line style injection is a documented seam, not a render-path patch.**
`TextArea.get_line(line_index)` (`.venv/…/textual/widgets/_text_area.py:1315`)
returns a `rich.Text` and its own docstring says *"You can stylize the Text
object returned here to apply additional styling to TextArea content."*
`TextArea._render_line` calls exactly that method and then layers cursor-line,
selection, bracket-match and cursor styles **on top** of it
(`_text_area.py:1440`, `:1460–1557`). The plain editor is created with
`language=None`, so no tree-sitter path is involved and there is nothing to
fight.

So spellcheck underlining is:

```python
# EditorTextArea, new method — the whole widget-side surface
def nhsd_set_spell_rows(self, row: int, spans: "tuple[tuple[int, int], ...]") -> None:
    self._spell_rows[row] = spans            # (start_col, end_col) per misspelling
    self._line_cache.clear()                 # cache key omits spell state (see below)
    self.refresh_lines(row)                  # ScrollView.refresh_lines → refresh(region)

def get_line(self, line_index: int) -> Text:
    line = super().get_line(line_index)
    for start, end in self._spell_rows.get(line_index, ()):
        line.stylize(Style(underline=True, color=self._spell_colour), start, end)
    return line
```

One caveat found while reading the cache: `render_line` memoises the strip in
`self._line_cache: LRUCache(1024)` keyed on a tuple that includes size, scroll,
selection, cursor, theme, bracket-match, wrap, line-number, read-only and
suggestion — **but not our spell spans** (`_text_area.py:1368–1398`). And
`ScrollView.refresh_lines(y_start, line_count)` only repaints a region
(`scroll_view.py:183`); it does **not** clear `_line_cache`. So the update path
must clear the line cache (cheap; whole-widget) when a row's spans change —
otherwise a stale, un-underlined strip is served back until the user scrolls.
This is the single non-obvious step; it is not a patch of the render path, it is
a cache-invalidation call, consistent with how the adapter already treats
Textual internals (measured against the pinned version).

Wavy vs straight: Rich/Textual `Style` supports `underline=True`; **curly
underline is not a `Style` attribute** in 8.2.8, so "squiggles" ship as a plain
underline (optionally coloured). A red underline is honest as "misspelled" and
matches the §14 rule that colour never be the only cue only if paired with the
status-line count (see §4). Recording this as a real limitation, not a TODO.

### IDE relationship (Phase A is editor-only — noted, not wired)
The IDE uses its **own** widget: `nhsd/apps/ide/editing.py::IdeTextArea(TextArea)`
plus `apply_language()` for tree-sitter highlighting. It does **not** share
`EditorTextArea`. The `get_line()` seam above exists for it too and would port,
but its highlight pass (`_render_line` `highlights` block, `_text_area.py:1494`)
also stylizes the same line — the port must clear `is_syntax_aware` interaction.
Out of scope for Phase A; noted per the brief.

---

## 3. How the child process layer works

`nhsd/services/launcher.py::LauncherService` is **the only sanctioned process
parent**. `tests/test_architecture.py` (`LaunchProcessTest`) bans, by AST across
every module except `launcher.py`:

- `subprocess` **import** (only `launcher.py` may import it);
- `os.system/popen/execv*/spawnl*/spawnv*` and any `create_subprocess*` call
  (the *only* exception is the "launch boundary" — `__main__.py`,
  `tmux_wrapper.py` — and even there only `os.exec*`, i.e. *replacing* this
  process, never spawning a child);
- `shell=True` anywhere.

So the hunspell child **must** be created through `LauncherService`, and no
`asyncio.create_subprocess_*` may appear in the editor app or any service other
than `launcher.py`.

Two spawn paths exist today:

1. **`await launch(argv, title=…)`** (`launcher.py:370`) — the batch path.
   `stdin=DEVNULL`, `stdout=PIPE`, `stderr=PIPE`, `start_new_session=True`,
   `preexec_fn=_set_pdeathsig`. Output lines are pumped by `_pump` into
   `Launch.stdout` / `Launch.stderr`, which are **`deque(maxlen=output_lines)`**
   ring buffers (default 500 lines × 512 bytes). `Launch.watch` is the
   supervision task; reaping is provable ("no zombies" is a stated property).
   **This path has no writable stdin.**

2. **`await launch_pty(argv, rows, cols, term, on_bytes=…)`** (`launcher.py:595`)
   — the embedded-terminal path. Real pty (`pty.openpty()`), child stdio on the
   slave, master read with `loop.add_reader`. It *does* accept input via
   `write_pty` / `write_pty_bytes(launch, data)` (`:747`, `:751`) and size via
   `resize_pty` (`:769`). This is the only bidirectional path the process layer
   exposes today.

**Lifecycle ownership** (what "no stray process" means concretely here, and what
to reuse — do not invent a second mechanism):

- Every child gets `start_new_session=True` (own process group, so a signal
  stops its grandchildren too) **and** `PR_SET_PDEATHSIG=SIGKILL` via
  `preexec_fn=_set_pdeathsig` (`:98`) — the kernel kills the child if the
  desktop dies without running teardown. (The 2026-11-28 incident that motivated
  it is documented at the top of `launcher.py`.)
- Per-child: `stop(launch, grace)` SIGTERMs the group then SIGKILLs after the
  grace (`:895`); `kill(launch)` SIGKILLs the group (`:914`); `_signal_group`
  uses `os.killpg` (`:966`).
- Whole-desktop exit: `shutdown()` / `shutdown_now()` SIGKILL the process group
  of **every tracked launch** (`:930`, `:947`). Because a hunspell child lives in
  the same `_launches` table, quitting the desktop already reaps it for free —
  **provided it is launched through the service**, which is exactly why the AST
  rule exists.
- Window-close ownership is the *view's* job, mirroring the terminal:
  `TerminalView` stores `self._launch`, and on the close path calls
  `self._launcher.close_pty(launch)` (`apps/terminal/view.py:303`) / guards the
  mid-spawn race with `_window_closed`. The editor's spellcheck child should
  follow the same shape: hold its `Launch`, and kill it in `EditorView.on_unmount`
  (which already cancels workers, `view.py:367`) via `launcher.stop(...)`.
- `nhsd/services/instance.py` is the *third* containment and is orthogonal: it
  reaps a **previous** desktop instance that is provably terminal-less (orphan
  fingerprint: `/proc/<pid>/fd/0` reads `<path> (deleted)`), proving dead before
  one SIGTERM. It does not own a live desktop's children — the launcher does.
  A hunspell child needs no change here; it inherits pdeathsig + group + the
  shutdown sweep.

### Consequence for "prefer one long-lived filter per session"

`hunspell -a` (ispell-filter mode) is a **stdin/stdout line protocol**: you write
words, it writes `& word 3 1: sug1, sug2, sug3` (misspelling + suggestions) or
`* word` (correct). A long-lived filter therefore needs writable stdin. The
sanctioned **batch pipe path gives stdout only** (`stdin=DEVNULL`), so it cannot
host a resident filter; the **only** writable-stdin path is the **PTY**. The
brief anticipated exactly this: *"If it only supports PTYs, say so and pick the
simplest correct option."* Options, with costs:

- **A. One-shot per debounced snapshot, no stdin.** Write the buffer to a temp
  file and `launch(["hunspell", "-a", "-d", lang, tmpfile])`, then read the
  `Launch.stdout` deque on completion. Reuses the batch path verbatim — no new
  launcher code, no resident child, lifecycle is the existing one-shot reaping.
  Cost: a fresh hunspell per check (dictionary load ~tens of ms), and a temp
  file on disk (must go through a bounded, cleaned-up write; §6/§9 temp rules).
  Simplest correct; the respawn cost is bounded by the debounce, not per-keystroke.
- **B. Resident filter over the PTY.** `launch_pty(["hunspell","-a","-d",lang])`,
  feed lines with `write_pty`, parse `on_bytes` (the `pty_raw` callback). One
  process per editor session, exactly the brief's preference. Cost: PTY output
  mixes the filter protocol with terminal echo / line endings, so the reader must
  be a small line-framing parser; and a PTY child is heavier than a pipe. Still
  reuses the whole existing lifecycle — no new machinery.
- **C. New `stdin=PIPE` batch method in `launcher.py`.** Cleanest long-term
  (true pipe filter, no PTY framing), but it extends the heavily-tested process
  core, and `launch()` currently has no streaming-stdin write API. Highest cost
  and the most blast radius; deferred unless A and B both prove wrong.

Decision for a future implementation: **start with A** (smallest footprint, zero
launcher change, provably no stray child), keep B as the upgrade if per-check
process cost shows up in measurement. Both keep hunspell inside the launcher.

Language / dictionary discovery: `hunspell` ships dictionaries per locale
(`en_US`, `en_GB`, …). The set present on a box is `*.dic` files under
`/usr/share/hunspell` (and the `myspell` compat dir), i.e. **filesystem data**
— it must be discovered at run time, exactly like themes are
(`services/theme.py::discover()`, `apps/settings/view.py::_theme_names`), **not**
hardcoded. This belongs in a service (`settings.py` must stay framework- and
I/O-free, per the comment at `settings.py:416`), e.g. a `spell_languages()`
helper that lists dictionary base names. `hunspell` itself is invoked by argv
list through the launcher, never a shell string (§9).

---

## 4. Where configuration hooks in (Control Panel AI category)

The `ai` category is today an **honest placeholder** (`categories.py:203–215`):
it carries `placeholder` info lines, `groups=()`, `renders=()`, and no schema
section. Two tests pin its placeholder-ness and are the ones that a real AI
settings section must update, not delete:

- `tests/test_settings_app.py::test_the_ai_category_carries_no_settings_and_no_fake_section`
  asserts `ai.groups == ()`, `ai.renders == ()`, non-empty `ai.placeholder`, and
  `not hasattr(default_config(), "ai")`.
- `tests/test_settings_app.py::test_categories_partition_the_schema_exactly_once`
  asserts every `settings.Config` field lands in **exactly one** category.

The categories.py docstring states the plan verbatim: *"the AI phase adds its
`AiSettings` section and converts this line — the table, the rail, the pane
machinery and the coverage test are already built for it."* So wiring spellcheck
config into the AI category is the authorised path, and the machinery is
already there.

**The apply path is fixed and must not be duplicated.** From `apps/settings/view.py`:

- `build_rows(config, *, theme_names=…)` (`:265`) projects `settings.Config`
  dataclass fields → `Row(section, key, kind, applies, options)`, in schema
  order. `kind` comes from the annotation; **an enum row is one that gets
  `options`** (like `theme.color_system`, `terminal.mode`, `shell.layout`). The
  pane slices this per category (`_build_entries`, `:433`).
- `edit(row)` (`:929`): a `bool` row flips in place; a row with `options`
  **cycles** through them; otherwise it opens the existing `PromptScreen`.
- `_apply(row, value)` (`:997`) → `_validate` calls `settings.validate({section:
  {key: value}})` → `setattr` on the live config → `_persist()` →
  `ConfigService.save()` in a worker → `config.changed` Signal publishes
  (`services/config.py:201`). That Signal is the *only* "re-read me" channel; the
  delivery lands one loop turn later.

For Phase A the minimum controls are exactly the two the brief names:

1. **enable / disable** → `AiSettings.spellcheck_enabled: bool = <default>`.
   Bool, cycles in place. Consumer: `EditorView` reads `config.ai.spellcheck_enabled`
   (via `_ai_settings()` mirroring `_editor_settings()` at `view.py:304`) and, on
   `config.changed`, either starts a check or clears all spans **without a
   restart** (satisfies the "toggling off removes squiggles" requirement). The
   honest `_APPLIES` tag is `LIVE` for the enabled flag (open window reacts to
   `config.changed`) — but `spellcheck_language` is `NEW_WINDOW` if the resident
   child is built once at mount (option B) or `LIVE` if each check respawns
   (option A). The consumer decides the tag (`_APPLIES` comment, `:208`).
2. **language selection** → `AiSettings.spellcheck_language: str = "auto"` with
   `options` populated from `spell_languages()` (dictionaries actually present),
   passed into `build_rows` the same way `theme_names` is — i.e. an extra
   discovery param threaded from the view, **not** a hardcoded list in the
   schema. If no dictionaries are found, `options` falls back to just `auto` and
   the editor shows no squiggles (degrade, never brick, §6).

`validate()` / `_sanitise()` (`settings.py:339`) carry the shape tools, with one correction this
note's design pass got ahead of itself on: the schema cannot enumerate the *discovered*
dictionaries (it must stay I/O-free, §11 P13's import rule), so what shipped is a shape rule —
`auto` or a dictionary-shaped token, else reset with a warning — and whether a name exists is the
consumer's question, the drift between the two spellings pinned by `tests/test_settings.py`. See
§0's findings for the as-shipped form. A stale configured language whose dictionary is no longer
installed falls back with a status note, not a failure to boot —
this is precisely `theme.name`'s "resolves or not inside the consumer" split
(`settings.py:400`, `_colour_setting`).

**Adding the `AiSettings` dataclass touches `SECTIONS` and `Config`**
(`settings.py:230–261`). §2's three-file cap does not apply to
`nhsd/services/` or `nhsd/settings.py`; the AI settings live in `settings.py`,
and the category *line* lives in `categories.py`. No new app, no new window, no
second settings system, no second section list — the brief's constraints hold.

---

## 5. Editor wiring design (async, non-blocking, capped)

Reuse `EditorView`'s existing worker discipline verbatim — it is the model
already in the file:

- **Never on the loop.** The check runs in a Textual worker
  (`run_worker(..., exclusive=True, group=…)`), reading hunspell results off the
  launcher's `Launch`/`config.changed` events, never blocking `on_text_area_changed`.
- **Debounce.** Typing sets a short timer (`set_timer(debounce, …)`) that cancels
  the previous pending check; the check starts only after the user pauses. Textual
  timers + exclusive worker groups already give "latest wins".
- **Snapshot the line store, off-loop.** `snapshot = await
  asyncio.to_thread(lambda: list(area.document.lines))`, the same move
  `_replace_all_worker` makes (`view.py:945`). Spell rows are computed against
  the snapshot, so a fast typist never races the buffer.
- **Cap document size.** A `SPELLCHECK_MAX_BYTES` / line cap; beyond it, skip and
  say "document too large to check" (a one-line status note is a UI change within
  "minimum needed"). This mirrors `SESSION_TEXT_CAP` and the file-service bounds.
- **Stall ⇒ no squiggles, never a frozen desktop.** A hung hunspell must not hang
  the editor. With option A the one-shot `Launch` is bounded by the launcher's
  own supervision + a worker timeout; on timeout, cancel the worker and leave the
  last (or no) spans. With option B a non-responsive PTY reader just never posts
  spans; the UI is unaffected. Either way the failure mode is "absent underlines",
  matching the existing "colour never bricks the editor" stance (`view.py:324`).
- **No new desktop keybinding.** Suggestions "on request" reuse the editor's
  existing dialog door (`PromptScreen`/`ChoiceScreen`) reached from the status
  line or a `TextArea`-bubbled chord that is *unbound at both layers* (the way
  `f2`/the search chords were chosen — `view.py:220–235`). Phase A needs none; if
  one is unavoidable later, propose it with its discoverability first, per the
  brief. (A live candidate is a menu/palette entry rather than a desktop-level key.)
- **No new session field, no new signal.** `save_state`/`load_state` are
  untouched; span state is derived (recomputed on focus/next edit), never
  persisted.

### §2 cap conflict to flag, not break
`apps/editor/` is **already at three files** (`__init__.py`, `text_area.py`,
`view.py`), the §2 maximum enforced by
`test_p2_apps_exist_and_are_small`. The hunspell child must route through
`services/launcher.py`, and the dictionary discovery must live in a service (not
`settings.py`). The editor-side glue fits *inside* the existing three files:
the `get_line`/`nhsd_set_spell_rows` methods go in `text_area.py`, the
worker/debounce/config-reading goes in `view.py`. If implementation later needs
a fourth editor file, that is a §2 conflict to report (as instructed), not to
route around by splitting the app.

---

## 6. Required tests for the future implementation (real processes, not mocks)

*(Implemented as delivered: the set below is what `tests/test_spellcheck.py` (24 tests), the
`AiSectionTest` in `tests/test_settings.py`, and the updated AI assertions in
`tests/test_settings_app.py` now run — see §0's test record for what actually landed.)*

The brief mandates real-process tests (the project's lifecycle work is covered
that way; unit tests alone proved insufficient). Minimum set, using the existing
`tests/helpers.py` + `run_test`/pty patterns already in `test_editor.py`,
`test_launcher.py`, `test_instance_reap.py`, `test_orphan_containment.py`:

1. A known misspelling is flagged (real hunspell child over a fixture buffer).
2. A correct word is not underlined.
3. **No hunspell present → degrades cleanly** (no child spawned, no squiggles,
   editor responsive) — this box currently exercises exactly this path, but the
   test must force it independently of the box.
4. **Closing the editor leaves no surviving child** — assert the hunspell pid is
   gone after `on_unmount`/close, mirroring `test_instance_reap`/orphan tests.
5. **A stalled process cannot block the UI loop** — spawn a fake that accepts but
   never replies; assert the loop still paints/takes keys (the §8 overshoot
   measurement style used in `test_driver_lifecycle`/`test_survival`).
6. **Toggling the setting off removes the squiggles without a restart** — flip
   `config.ai.spellcheck_enabled` through the real `_apply → save →
   config.changed` path and assert spans clear on the already-mounted view.

Order of runs the brief demands: focused editor tests → `test_architecture.py` →
full suite, reporting exact counts and pasting failures verbatim (never dismissed
as environmental).

---

## 7. Decisions & tradeoffs, condensed

- **Underline via `get_line()` override, not a render-path patch.** Documented
  seam; cost is one `LRUCache.clear()` + `refresh_lines` per changed row because
  the cache key omits spell state. Straight underline only (8.2.8 has no curly).
- **Hunspell stays inside `LauncherService`.** AST guard forbids any other
  spawn. Chosen footprint: option A (one-shot, temp-file arg, read the
  `Launch.stdout` deque) first, option B (resident PTY filter) if measurement
  demands it. No new launcher method (option C) unless A and B both fail.
- **Config in the AI category** via a new `AiSettings` section + converted
  category line; update (don't delete) the two AI placeholder tests; language
  options discovered from installed dictionaries, threaded into `build_rows`
  like `theme_names`. Existing apply path only.
- **Everything async, debounced, size-capped, stall-degrades-to-nothing**,
  reusing the editor's existing worker/`to_thread`/config-`changed` patterns.
- **IDE not wired** (separate `IdeTextArea`); noted only.
- **No desktop keybinding, no new session field, no new signal** in Phase A.

Blocked on: hunspell being installed on the box (a system package, like tmux),
which the current environment lacks.
