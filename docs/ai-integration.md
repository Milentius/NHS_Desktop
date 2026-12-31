# AI integration — working note (Phase A: spellcheck · Phase B1: local chat)

> Status: **Phase A implemented (2026-11-29); controls re-homed 2026-11-30; Phase B1 implemented
> (2026-11-30); B1 field-fixed 2026-12-01 (§0d: the click double-fire that made the enable toggle
> unturnable, the first real human round trip, the model-discovery guard); the model row became a
> discovered picker 2026-12-01 (§0e: the click-time probe with its visible wait, the reasoned
> free-text fallback, the LIVE-tag decision — and the resize-focus finding, investigated, named,
> and reported as the general WM behaviour it is rather than patched here — **now fixed, 2026-12-03:
> §0e's own prescribed repair shipped in `wm/manager.py`, and the panel is no longer the only witness,
> because the Files control case is pinned alongside it**).** hunspell 1.7.2 was installed on the box (with `en_AU`/`en_GB`/`en_US`
> dictionaries in `/usr/share/hunspell`) after the blocked design pass recorded below, the design
> was approved, and it shipped — with the deviations and measured findings in **§0**. The next day
> the two settings moved from the AI category to the **Editor** category with a migration path:
> see **§0b**. **§0c** is the Phase B1 record: the local AI chat service (`services/ai.py`), the
> revived **AI** settings category (`AiSettings`), and the editor's `f9` chat panel
> (`widgets/ai_chat.py`) — and it names what B1 **defers**: the IDE panel wiring, streaming,
> conversation history, remote providers/auth, and document-aware prompts — **§0j** is chunk AI-1's
> record (2026-12-18): the second request dialect (`ai.protocol`: Ollama or OpenAI-compatible) and the
> day `api_key` stopped being a reservation, which delivers the *auth* half of that deferral list and
> leaves the rest of it standing. The original inspection
> sections (§§1–7) remain as the design record; where they and §0/§0b/§0c disagree, those record
> what the code does.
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

## 0c. Phase B1 implementation record (2026-11-30): local AI chat — service, settings, panel

**What shipped** (the brief's decisions, implemented as written; deviations in their own section):

* `nhsd/services/ai.py` (new service): **stdlib `urllib.request` transport, blocking, designed to
  be called from a worker thread** — no new dependency (§10's two pins stand), no curl child, and
  *no child at all*: B1 is HTTP, not argv, so `LauncherService` is not its owner and the §5 AST
  rule is untouched. `GET /api/tags` discovers models; `POST /api/chat` with one user message,
  `"stream": false` and `"think": false` answers once, complete (the flag's measurement, below). Status is `unreachable / reachable / model_missing`
  (+ `disabled`, the gate the brief's enabled-default demands); every failure returns an `AiError`
  with a `kind` — nothing raises into the UI, and an unexpected transport shape is caught and typed
  too (a test hammers five exception shapes, `ValueError` included, and the service answers data to
  all of them). Prompt and response text never reach disk (the module imports no filesystem) nor
  the log (log lines name kinds and origins only); the base URL is displayable only as
  `scheme://host[:port]` — `.username`/`.password`/`.netloc` are never read, and the schema refuses
  credential-bearing URLs at the door.
* `AiSettings` in `nhsd/settings.py`: `enabled: bool = False`, `base_url: str =
  "http://127.0.0.1:11434"`, `model: str = ""`, and **`api_key: Optional[str] = None` — carried,
  never read** (decision 4's "additive, not a refactor": the field round-trips through
  validate/save, `services/ai.py` builds no `Authorization` header with it, and
  `tests/test_ai.py::test_no_authorization_header_is_ever_built` pins that half). Registered in
  `Config`/`SECTIONS`; `_sanitise` gained three shape checks (`_ai_base_url`, `_ai_model`,
  `_ai_api_key`), all pure string logic — the validator stays import-light (§11 P13), IPv6
  literals included; and `_build` learned that an explicit JSON `null` on a field whose default is
  `None` *is* the default (silent), so the reserved key can be written nullable without warning
  every boot.
* **The AI category revived as real settings** (`apps/settings/categories.py`):
  `Group("Assistant") = ai.enabled`, `Group("Endpoint") = ai.base_url, ai.model`, placeholder
  lines now stating what B1 does *not* wire. `build_rows(…, ai_models=…)` cycles the model row
  over **discovered** names — `SettingsView.on_mount` probes `services/ai.py` off the loop
  (`_ai_probe_worker`, `asyncio.to_thread`) **only while `ai.enabled`**; silence means no options
  and the row stays a free-text prompt the schema clamps to shape (the theme/dictionaries rule,
  third application, §6). `ai.api_key` is **not** a panel row — a knob nobody reads is §10's
  creep — and the categories table declares that one exemption in
  `RESERVED_PANEL_FIELDS`, which the coverage test asserts is *exactly* that set.
  Apply tags: all three rows `LIVE` (the service reads the live section object per request; the
  open panel re-probes on `config.changed`). The spellcheck-era placeholder assertions were
  superseded — see the list below, none deleted, none weakened.
* `nhsd/widgets/ai_chat.py` (new shared widget, **outside both app packages** per decision 5 —
  `apps/editor` is at the §2 three-file cap and stays there): `AiChatPanel`, one prompt `Input`,
  one response `Static`, exactly two buttons (`Insert`, `Clear`), one note line. It posts
  `Submitted` / `InsertRequested` / `Cleared` and owns **zero** I/O: no services import, no
  thread, no timer, no binding (keys bubble — the panel binds nothing, so the view's `f9` works
  from inside the prompt field). Model text enters display through `escape`/`strip_control`,
  line by line so paragraph shape survives; the note is one line by construction.
* `EditorView` wiring: `f9` toggles the panel (app-local, same provenance as f2/f8 — `TextArea`
  binds f5/f6/f7, `Input` binds no f-keys, no desktop chord owns f9, the IDE's f9 lives in the
  IDE window); the hint line gained `· f9 ai`; the panel mounts between text and status (`mount
  panel before=#editor-status`), so nothing is overlaid or hidden. **The panel's own floor**
  (`AI_PANEL_MIN_COLS=48`, `AI_PANEL_MIN_ROWS=7`, +4 rows of editor chrome) is checked against
  the window's content area: below it, `f9` declines, emits one notification naming the fix
  ("widen and raise"), and opens nothing — the (32, 8) and 46×13 resilience cases are exactly
  those declines; an open panel whose window shrinks below the floor closes itself for the same
  reason. **AI-4 note (2026-12-30):** that width figure was 48 as written here and was never a
  door — it was exported and read by nothing, and the panel's own box is 38 columns at the dock's
  floor; `AI_PANEL_MIN_COLS` is now the honest **38**, pinned to the measurement (§0n). The row
  figure and the decline behaviour described here are unchanged. Requests run on the exclusive `editor-ai` worker group via `asyncio.to_thread`
  (`editor-ai-status` for the probe); while busy the panel ignores submits; a second `f9` closes
  mid-request and the answer is then discarded at the result gate (`_ai_panel is not panel`);
  `on_unmount` cancels every worker as before. `Insert` is one `TextArea.insert(response,
  location=cursor)` — the same edit door typing uses — so it dirties, bumps the spellcheck
  revision, and **one ctrl+z reverses it**, at character offsets (correct in multibyte buffers,
  tested). No new session fields, no new signals, no desktop-level keys.

**The bounds, chosen and justified** (constants at their definitions, all patched by tests):

A measured B1 reality worth stating: the models on this box are *reasoning* models
(`qwen3.5:*`, capabilities include `thinking`). With the bare `{model, messages, stream:false}`
body, a cold 0.8B hit the 300 s ceiling answering one word — first as a recorded live-test
**failure** (kept in this file's history on purpose), then as an honest skip once the test grew
the capacity branch; with `"think": false` added to the request body, the same box answers in
**seconds** (0.7 s warm for one word). So B1's POST carries exactly four keys — `model`, one
`messages` entry, `stream: false`, `think: false` — pinned literally by
`test_chat_body_is_the_pinned_minimal_shape`, because the panel renders one plain answer and no
thinking trace, and a feature that takes minutes per word is not a feature. Servers predating the
field ignore unknown keys; always-thinking models accept `think: false` as documented. The
timeout ceiling stays 300 s as the absolute stall bound — with the flag it is a guard, not the
expected wait.

| bound | value | why (measured where measurable) |
|---|---|---|
| `STATUS_TIMEOUT_SECONDS` | 2.0 s | localhost `/api/tags` answers in ms when up; a closed port refuses instantly; the cap exists only for pathological hangs, so the panel's why-line always lands. |
| `REQUEST_TIMEOUT_SECONDS` | 300.0 s | a non-streaming completion holds the socket until the **whole** answer exists. Measured on this box 2026-11-30: one-word round trips with `think:false` ran 0.7–44 s (warm 0.8B; cold 2B at 44 s, of which 42.8 s model load), while reasoning traces *without* the flag pushed a cold 4B past 120 s outright (the first live-test failure — it moved this number from the brief-era 120 s) and a cold 0.8B past 300 s before `think:false` made the wait honest. An SBC with a bigger model needs a multiple again; past the ceiling a request is a stall: typed `TIMEOUT`, dropped. |
| `MAX_PROMPT_CHARS` | 8 192 | B1's prompt is a typed question (≤ ~1 300 words), not a document (document-aware prompts are deferred); the cap is also the no-unbounded-body guarantee. Refused as `PROMPT_TOO_LARGE` **before** any socket opens. |
| `MAX_RESPONSE_CHARS` | 16 384 | the response region is ~4 rows on a default window; beyond this a terminal reader gains nothing. Truncation is reported (`truncated=True`) — the `Launch.dropped` honesty pattern restated for HTTP. |
| `MAX_RESPONSE_BYTES` | 128 KiB | bytes ever read from a response: normal Ollama JSON is a few KiB; a flooding server gets bounded memory and a `BAD_RESPONSE`, never OOM (§8). |

**Cancellation semantics, stated honestly.** A thread blocked inside `urllib` cannot be
interrupted in stdlib Python. What B1 delivers, and `tests/test_ai.py` measures: closing the
panel or window cancels the Textual worker, the answer is discarded at the result gate and never
paints, **the parked request thread drains on its own within the socket bound** (a test runs a
real stalled opener, closes the window mid-flight, and waits for the in-flight marker to empty),
and because the feature spawns **no process**, the launcher table is provably untouched (asserted
empty). The test-suite teardown of the whole desktop also ends the loop's default executor.

**Assertions the phase changed** (superseded expectations, updated in place — nothing deleted,
nothing weakened; each names its new truth):

* `tests/test_settings.py::EditorSpellcheckTest::test_defaults` — `spellcheck` default is now
  **False** (the flip, below); the old "no `ai` section may exist" line moved to
  `AiSectionTest::test_defaults`, which asserts the section exists **and ships disabled**.
* `test_editor_spellcheck_override_round_trip` — the interesting override since the flip is
  `True`; asserts the on-override persists.
* `test_unrelated_ai_keys_still_report_as_unknown` — with `ai` a real section again, a stray key
  is reported as `ai.provider: unknown setting` (inside the section) rather than a whole unknown
  block; the test also pins the revived default.
* `test_legacy_bool_garbage_degrades_like_the_new_key` — "the default stands" is now False.
* `tests/test_settings_app.py`: the header docstring's AI bullet;
  `test_the_ai_category_holds_no_settings_after_the_spelling_move` →
  `test_the_ai_category_carries_the_provider_rows_and_nothing_fake` (three refs in order, the
  reserved set exactly `{"ai.api_key"}`, deferred-features lines);
  `test_categories_partition_the_schema_exactly_once` — partition now
  `listed ∪ RESERVED_PANEL_FIELDS == fields`, disjoint, and renders still inside refs;
  `test_apply_tags_name_the_real_consumers` — three new `LIVE` expectations for the `ai` rows;
  desktop `test_the_ai_category_holds_no_settings_but_still_says_something` →
  `test_the_ai_category_carries_the_real_rows_and_persists_them` (rows, toggle, refused
  credentials, persisted override) plus a new `…_model_row_cycles_endpoint_models…` desktop test;
  `test_the_editor_category_carries_the_moved_spelling_rows` — the enter-toggle assertion flipped
  with the default (`False → True`);
  `SectionHeadingUnitTest::test_the_ai_placeholder_has_no_headings` →
  `test_the_ai_pane_heads_its_two_groups` (the no-headings path stays proven through the
  info-line machinery, the AI pane now has headings);
  `PaneResilienceTest` — the AI pane must show **three real rows** at 80×24 and 46×13, not an
  info-only pane.
* `tests/test_registry.py::test_specs_do_not_restate_the_geometry_defaults` — the audited
  overrides list grows from two apps to four (`terminal (72, 20)`, `editor (64, 16)`); plus two
  **new** geometry tests (spec sizes open whole on screen; at the 80×24 floor the two windows
  tile side by side, audit-clean, content usable, and the panel declines honestly in a 40-cell).
* `tests/test_spellcheck.py::SpellcheckEditorTest._open_editor` — each desktop spellcheck test now
  switches `editor.spellcheck = True` explicitly (the feature's assertions are unchanged; the
  default is what moved).

**The spellcheck default flip (behaviour change, called out).** `editor.spellcheck` ships
**False** from B1: a first-time clone must not open with red underlines through every source file.
**Existing users who never touched the key lose their squiggles** — one enter in Control Panel →
Editor → Spelling (or a written `editor.spellcheck: true`) puts them back; the CHANGELOG names it
in the same entry. The legacy `ai.spellcheck_*` migration (§0b) is untouched and still wins for
users whose files carry the old key.

**Deviations from the brief, and why** (each small, each deliberate):

1. `ai.api_key` is schema-reserved but **not a panel row**. The brief demanded the nullable field;
   showing a knob with no consumer contradicts §10 and the file's own "nothing fake" rule, so the
   coverage test carries one named exemption (`RESERVED_PANEL_FIELDS`) instead of a fake row.
2. The panel **closes itself when the window shrinks below its floor** (with one status word).
   The brief governs opening; keeping it open through a smaller resize would steal the text area's
   last rows — the overlay the "never hide existing controls" rule forbids.
3. `Insert` is inert while a request is in flight (the response shown is the *previous* answer;
   inserting a stale answer at the cursor is honest, but the busy latch makes "the answer you see
   is the answer you insert" the rule, and the panel disables the button anyway).
4. The live-Ollama class also covers the `/api/generate` compatibility read (the brief allows
   either endpoint); B1 *writes* `/api/chat` and *reads* both shapes.

**What B1 defers, plainly.** The **IDE** panel wiring (the shared widget is ready; the IDE view
is not touched); **streaming** (token-by-token rendering, per-response progress); **conversation
history**, context-window management, token counting; **remote providers and auth** (no API keys
sent, no non-local hosts encouraged — the field is reserved, the header never built);
**document-aware prompts** (selection or file as context); model pull/management UI; usage
metrics. Each was B1's brief's deferral, not a finding; the next phase picks from this list.

---

## 0d. Field-fix record (2026-12-01): the click double-fire, the first real round trip, the model guard

B1's harness was green and the box disagreed. The three field findings, in cause order:

1. **`ai.enabled` could not be switched on (the real bug, now named and fixed).** One physical
   click on a `SettingRow` produced **two** `ListView.Selected` messages: `events.Click` has
   `bubble=True`; the left-button path called `super()._on_click(event)` (posting
   `_ChildClicked` → `Selected` → `edit()` once) **without stopping the event**, and Textual
   8.2.8 then re-delivered the same click to the inherited `ListItem._on_click`
   (`_list_item.py:30`) — a second `_ChildClicked`, a second `edit()`. For a bool row the pair
   is toggle-then-untoggle: net zero, so the Value cell never moved, and `overrides_of`
   *correctly* dropped `enabled` from the write (`False == default`) — exactly the box's file
   (`model` present from its single prompt-apply, `enabled` absent). Str/enum rows masked it
   (the first `Selected` opens the modal that swallows the second), and the B1 tests drove bools
   with **enter** — one `Selected`, clean — so the harness never saw the pair. It is **not** the
   bool/int subclass trap and **not** the null-on-None-default `_build` branch: each was probed
   and cleared first (`_coerce` returns real `True`/`False`; `validate({"ai":{"enabled":True}})`
   is warning-free; the branch only matches a field whose default is `None`). The fix is the
   button-3 path's discipline applied to the left path: `event.stop()` + `event.prevent_default()`
   before `super()._on_click(event)` — one gesture, one edit, for every row kind. Pinned by
   `test_a_single_click_on_the_bool_row_toggles_once` (single click → one change → `on` rendered
   → `enabled: true` on disk → a freshly-opened editor's f9 line reads not-disabled), which
   fails verbatim with the stop removed.
2. **One real chat round trip, finally made by hand.** With the toggle fixed, on this live box
   with the correct name (`qwen3.5:0.8b`): click-enable → disk
   `{"ai": {"enabled": true, "model": "qwen3.5:0.8b"}}` → fresh editor → `f9` → `ready ·
   qwen3.5:0.8b` → prompt "Reply with exactly this word and nothing else: CHAIN_OK" → the panel
   rendered **`CHAIN_OK` in 4.6 s** (warm; 9.2 s on the cold-load first pass), `Insert` placed it
   at the cursor, dirty flipped. `REQUEST_TIMEOUT_SECONDS` stays 300 s — the real numbers
   (<10 s) confirm it is a stall guard with wide margin, and raising or lowering it was out of
   the fix's scope per the brief.
3. **The malformed name was silent; now it is not.** `qwen3.5:0:8b` passes the *shape* validator
   on purpose (a colon is legal in a tag; the schema cannot know real names — §6's split, same
   as dictionaries). The guard is the discovered list, and it now speaks in both doors it already
   had: the f9 panel says `model {name} is not on the endpoint — pick one in Control Panel ▸ AI`
   (its `MODEL_MISSING` status line, which finding #1 had kept unreachable), and the Control
   Panel's AI pane appends the same fact, in yellow, to its **existing status line** whenever the
   last probe returned a non-empty list excluding the configured name. When the endpoint is down
   or empty there is no list, nothing is flagged, and free-text entry stays legitimate —
   discovery is a check, not a requirement. No new row, no new widget, no modal.

*(One harness footnote recorded honestly: driving `NhsdApp()` directly in a script ignores an
existing config file — the test constructor boots on shipped defaults and production `main()`
performs the load. The first chain attempt "failed" for exactly this reason; it is the existing,
tested boot design, not a bug, and the corrected chain in #2 passed.)*

---

## 0e. Model picker + the resize-focus investigation (2026-12-01)

**The model row is now a selection, not an entry.** Clicking (or enter — one door) `ai.model` in
the AI pane opens `ModelPickerScreen` (settings `view.py`), a house-family modal whose body is
the framework's own `OptionList` — arrows, enter, and a real click behave like every other list
on this desktop (§0: no second selection system). The names on it are the endpoint's, **verbatim**:
Ollama answers `qwen3.5:0.8b`, a LAN LM Studio answers `qwen/qwen3.5:0.8b`, and nothing here
rewrites either — provider naming differences disappear because the list is not typed. The
`spell_languages`/`theme_names` mechanism is untouched: the mount-time probe still threads
discovered options into `build_rows` (markers, the validate clamp, the safety line all read it),
and the click probes the endpoint **again** off the loop — the dropdown shows what the server has
*now*, not what the panel remembered.

* **The accepted wait, made visible.** Opening the picker shows a busy line (`contacting …`,
  hint `waiting for the endpoint…`) while the click-time probe runs. The wait is bounded by the
  service's own `STATUS_TIMEOUT_SECONDS` (2.0 s) and never touches the event loop
  (`asyncio.to_thread`, the one door §8 allows); `ai.enabled` False short-circuits inside the
  service, so the off case falls back instantly. A test gates the answer on a real
  `threading.Event` and asserts the wait state renders, then the names land verbatim.
* **Fallback, with the reason stated.** Off / unreachable / reachable-but-empty: the picker
  dismisses into the **existing** free-text prompt so offline config editing keeps working, with
  the one-line why above the ordinary question (`AI is off — turn it on to list models, or type
  a name` / `cannot reach {endpoint} — type the model name` / `the endpoint has no models yet —
  type the model name`). The typed value rides the same `validate → _apply → save` path. The
  panel's list of truth is the *last real answer*: a probe that now answers empty clears the
  cached options, so a stale list cannot veto a name typed against the fallback (§6: discovered
  data is not state).
* **The safety net stands.** The yellow "model … is not on the endpoint" status line
  (§0d #3) is unchanged; the picker makes reaching it rare, not impossible — a name saved while
  a different endpoint was awake still surfaces there on the next probe.
* **One click is one picker.** The click tests drive a **physical** `Pilot.click(button=1)`, not
  enter, so the §0d #1 `event.stop()` fix is guarded by this feature too: a recurrence would
  stack a second `ModelPickerScreen` (the messages are already queued when the modal opens;
  nothing swallows them) and `test_one_real_click_on_the_model_row_opens_the_picker_once` fails
  on its exactly-one assertion.
* **Assertions modified (superseded, in place — nothing deleted or weakened).**
  `tests/test_settings_app.py::test_the_ai_model_row_cycles_endpoint_models_when_the_probe_answers`
  → `test_the_model_row_opens_the_picker_and_applies_the_picked_name`: the enter route, the
  discovered-options check and the persistence assertions all survive, retargeted to the
  picker's truth (enter opens the modal, one selection is one apply); the silent-endpoint half
  moved into the dedicated fallback test, strengthened with a reason-line assertion. The pure
  `build_rows` test keeps every assertion (the threading mechanism is intact), docstring reworded.
  Four tests join: `test_one_real_click_on_the_model_row_opens_the_picker_once`,
  `test_the_model_picker_shows_a_busy_state_while_a_slow_endpoint_answers`,
  `test_the_model_row_falls_back_to_free_text_with_the_reason`,
  `test_the_model_picker_esc_cancels_without_touching_anything`. §0d's bool-click test, the
  model-guard status-line test and every other suite pass unmodified; net count 1 975 → 1 979.
* **Apply tag: LIVE stands, decided.** Curating the value changed *what* can be chosen, not
  *when* a choice lands. The consumer holds the live `config.ai` section (`AiService` reads it
  per request), and the open `f9` panel subscribes to `config.changed` and re-probes its status
  line (`EditorView._on_config_changed`; pinned by
  `test_config_changes_move_the_open_panels_line_without_a_restart`). A model edit therefore
  moves the *currently open* editor panel's next answer with no new window — `NEW_WINDOW` would
  claim the open window keeps the old name, which is false and would now also contradict the
  panel's own live status line. No editor-panel refresh was needed: it already exists.

**The resize-focus investigation: a general WM behaviour, reported not fixed.** *(2026-12-03: **this
item is closed** — the prescribed fix below shipped as `8b43d28` with its hardening follow-ups
(`ActiveWindowFocusTest` in `tests/test_wm.py` and `tests/test_filemanager.py`, and
`tests/test_ai.py::test_the_prompt_regains_focus_when_clicked_back_after_clicking_the_text`). The
record stays as written; the closure and the one correction measurement forced are immediately after
it, and the architecture note is `architecture/development-notes.md`, "the already-active window
stopped overruling deliberate clicks".)* The box report —
f9, the prompt holds focus, *resize the window*, then the prompt can never be clicked back —
reproduces. The cause is **not** resize and **not** this panel:

* Measured (headless desktop, real `WindowLayer` mouse events — `tmp_repro/repro_focus2.py`):
  a plain click on `#ai-prompt` steals focus to the text area **without any resize** (the bug is
  not resize-specific); `apply_desired` and the workspace `Resize`/clamp path **keep** the
  panel's focus (the layout pass is innocent); a grip-drag resize does reset — because its first
  act is a mouse *press* inside the window; and a title-bar click of the already-active window
  resets identically (any press, any window).
* The mechanism: `Window.on_mouse_down` posts `ActivateRequested` for every press →
  `WorkspaceScreen` → `WindowManager.focus` — whose **already-active** branch deliberately
  re-asserts `_keyboard_focus` (the §4 border-click fix: Textual 8.2.8 drops focus on the
  non-focusable border, so the WM asserts `initial_focus()` again). In the editor that lands on
  `EditorTextArea`, overriding the `Input` focus Textual itself had just set (
  `Screen._forward_event` focuses the clicked widget *before* message handlers run — hence the
  "cursor for a moment, then snaps back").
* This re-assert predates Phase B1 (introduced with the P8-era WM fixes; `wm/manager.py`,
  `wm/window.py`) and resets focus for **any** window whose content has more than one focusable
  destination — measured as a control in the pre-B1 **Files** app: focus `#files-tree`, click it,
  focus lands on `#files-table` (`initial_focus()` stole it; `tmp_repro/repro_files_control.py`).
  The panel only *exposed* it, because before f9 the editor had exactly one focusable child.
* Per the brief's own stop rule, this is reported as the broader bug it is rather than silently
  patched here. Candidate fix for the follow-up task, stated with the evidence: in
  `WindowManager.focus`'s already-active branch, re-assert only when focus was actually lost
  (`app.focused is None`, or `focused` not under this window) — which preserves the border-click
  case the §4 fix exists for, and stops overriding deliberate click choices.

**Closed 2026-12-03 — the candidate fix shipped, with one correction from measurement.** The branch
now computes exactly that predicate (`nhsd/wm/manager.py`, `WindowManager.focus`): re-assert unless
focus sits on a focusable **descendant** of the already-active window. The correction is about
*where the keyboard goes* on a chrome press in this harness. §4's original wording says Textual
"drops focus" on the border, and the follow-up task wrote the branch as "re-assert when the press
*lost* the keyboard"; measured with `Screen.get_focusable_widget_at` (which walks up from the widget
under the point to the first focusable ancestor), a press on the border, the title bar or a
non-focusable body region resolves to the **`Window` frame** — `Window.can_focus` is True — so focus
is not `None`, it is the frame, and it is only `None` on a classic pty (where 8.2.8 delivers the
initial `MouseDown` with `widget=None`, the same fact §4's hit-test note records). Both states are on
the re-asserting side, so §4's promise is intact either way; the comment in the code now states the
invariant as measured rather than as first described, and
`tests/test_wm.py::ActiveWindowFocusTest::test_a_press_on_the_frame_re_asserts_the_initial_focus`
asserts the frame routing itself (`get_focusable_widget_at(...) is window`) instead of trusting a
`set_focus(None)` stand-in — which is the difference between pinning the predicate and pinning one
simulation of it. The window-to-window activation path, tab-cycle semantics, `_keyboard_focus` and
`focus_content` are untouched; the taskbar re-click of the already-active window now changes nothing
while its keyboard sits inside its own content (which is §4's 2026-10-03 decision that the re-click
should not reorder or re-home anything), and still re-asserts when the keyboard has no home. The
whole truth table — descendant, frame, `None`, and another window's child — is pinned by the four
cases of `tests/test_wm.py::ActiveWindowFocusTest`, with Files' control case and the owner's `f9`
story in `tests/test_filemanager.py` and `tests/test_ai.py`; the delivery record is
`architecture/development-notes.md` (2026-12-03).

---

## 0f. Phase B2 implementation record (2026-12-05): inline AI edits — the f5 door, the folded Chunk A, the review overlay

**Provenance, stated because it changed the chunk.** The B2 brief arrived with three premises
that measurement disproved, the agent's STOP-and-report caught them, and the owner re-ruled on
2026-12-05 before any code was written: (1) the invoke key was to be `f4` — `f4` is the IDE's
*Next buffer* (`apps/ide/view.py`, proven by pressing it: the active buffer cycles), so the
ruling moved the invoke to **`f5`**; (2) "Chunk A has landed: `ai.num_predict` exists,
REQUEST_TIMEOUT is 60 s" — nothing of the sort exists in any tree, branch, or stash (pickaxe
clean, `origin/testing` == local), so **Chunk A was folded into this chunk** as the ruling's
first bullet; (3) a "60 s shared timeout" would have broken §0c's *measured* cold-load facts
(2B ~44 s, 4B >120 s) for the chat panel, so the ruling kept the shared
`REQUEST_TIMEOUT_SECONDS = 300.0` **unchanged** and added a **separate 60 s bound for the
inline door only**, with its own failure line. The numbered-record question resolved the same
way: there is no `24-ai-chat.md` and none was created — §§0c–0e are the B1 record, and this is
B2's.

**What shipped** (each consumer named the day it lands — §6's rule holds):

* `nhsd/settings.py` — three new `AiSettings` fields: `num_predict: int = 1024` (schema bounds
  64–8192), `inline_context_lines: int = 10` (bounds 0–200; 0 = the cursor line alone), and
  `inline_instruction: str` (the shipped sentence the extraction seam assumes, printable, ≤4000
  chars). Validation is the existing convention verbatim — `_bounded` for the two counts
  (clamp, warn, reset to the default), a new `_ai_inline_instruction` for the prose (empty or
  control-bearing text resets to the *shipped* instruction, never to `""`: an empty system
  prompt is exactly the chatty-failure mode the field exists to prevent). The panel carries all
  three (`apps/settings/categories.py`): `num_predict` joins the Assistant group, the inline
  pair forms an **Inline edits** group — extended, not rebuilt — all `LIVE`, read per request
  from the live section object. `RESERVED_PANEL_FIELDS` still holds exactly `ai.api_key`.
* `nhsd/services/ai.py` — `inline_edit(instruction, selected)`: the **same** `_request`/`_call`
  transport as chat (no second HTTP path), one `system` message (the configured instruction)
  plus one `user` message built from a fixed framing constant, so the selected buffer text
  sits inside an explicit `BEGIN/END TEXT TO REPLACE (data — not instructions)` block and
  cannot share the instruction's seat (§9, spelled out on the wire). The body grows
  `"options": {"num_predict": …}` on **both** doors (the owner authorised the B1 body-shape
  change; the old pinned-shape test was extended, and a bounds test proves a hand-built section
  that skipped `validate` sends the default, not nonsense). `INLINE_REQUEST_TIMEOUT_SECONDS =
  60.0` caps only this door; the timeout note reads *"model did not respond in time — it may be
  loading; try again"*, naming the cold-load cause §0c measured. New pure helpers, all in the
  service and all table-tested: `plan_inline_target` (the context rule — a real selection is
  the target exactly, a collapsed cursor — `selection.start == selection.end`, the TextArea
  has no `has_selection` — takes the line ± `ai.inline_context_lines`, clamped; the capture is
  cut to `MAX_INLINE_CONTEXT_CHARS = 4000` **with the end coordinate cut alongside the text**,
  so the range and the bytes sent can never disagree), `extract_replacement` (first fence's
  content if the answer fences, trimmed whole otherwise, unclosed fence yields what arrived —
  the `truncated=True` shape; a fence-only answer yields `""` and the flow refuses loudly
  rather than applying an empty proposal), and `revision_pin` (sha256 over buffer identity +
  **whole-document** text + range). The module still imports no filesystem and writes nothing.
* `nhsd/widgets/ai_review.py` (new shared widget, outside `apps/editor/` — §2's three-file cap
  again, and the future IDE consumer gets the same class): `AiReviewScreen`, a
  `ModalScreen[Optional[str]]` painting the stdlib `difflib` unified diff of old-vs-proposed,
  the range's 1-based line numbers in its header, and exactly three answers — `a` apply, `r`
  reject, `esc` cancel (dismiss `"apply"`/`"reject"`/`None`). Key mechanics are the dialog
  family's, verified against 8.2.8's actual dispatch (not assumed): a/r/esc are **priority**
  bindings (the ConfirmScreen mechanism), and the overlay deliberately carries **no**
  key-swallowing `on_key` — measured at the venv source, `_modal_binding_chain` (screen.py)
  already cuts key resolution at the modal (the window behind is off-chain for both binding
  passes), while `App._check_bindings`' non-priority pass runs *after* the DOM bubble
  (app.py:4342), so a blanket stop would only break the diff body's own scroll keys. The one
  true leak was the app's own priority `q` — answered by the first `quit_veto` any dialog
  implements (§11 P7's door): the desktop cannot exit through an unanswered proposal. Focus demonstrably leaves the TextArea: the
  diff body is a `VerticalScroll` which takes the keyboard for paging and consumes no
  printables. One documented divergence from `ai_chat.py`'s display rule: diff lines keep
  TABS (indentation is review-visible data; a code diff whose indent silently vanishes would
  describe bytes the apply does not write) while every other C0/C1 control still drops. Beyond
  `DIFF_VIEW_ROWS = 200` diff rows the tail is counted and named, never silently dropped.
* `nhsd/apps/editor/view.py` — the f5 flow, one method per step: `action_inline_ai` (guards:
  mid-load/mid-replace/a modal up/one request in flight; empty target declines with one
  notification) captures + pins, then a `PromptScreen` asks for the instruction — **esc
  cancels cleanly, nothing is sent** (asserted with a spy that counts `/api/chat` calls).
  `_inline_ai_worker` runs the request on `asyncio.to_thread` under an exclusive
  `editor-ai-inline` group; the editor keeps painting and taking buffer edits throughout. The
  result gate is the §0 P4 posture restated: window gone (`_torn_down` — `on_unmount` cancels
  the worker) or token moved (`open_path` bumps it — a buffer switch drops the answer) means
  the reply belongs to nobody: no paint, no overlay, no exception; the thread ends inside its
  60 s bound. `_review_inline_ai` routes the overlay's answer: reject/cancel leave the buffer
  byte-identical (one status word, no notification); apply **re-checks the pin against the
  live document** and any drift — typing, an open, a rename — refuses with a notification that
  names the fix (`press f5 to ask again`); v1 has no re-anchor magic. Unchanged, it runs
  `area.history.checkpoint()` + `TextArea.replace(..., maintain_selection_offset=False)` —
  the same edit door P18's replace and B1's insert use, so `Changed` → dirty → repaint ride it
  and the §0c "host places it, insertion logic never duplicated" seam holds: the overlay owns
  zero documents.

**The one-undo verification** (the ruling asked for it at the venv source, not a test of luck):
`TextArea.replace` is `edit(Edit(insert, start, end))` — one `Edit` → `history.record(edit)` →
one entry in `_undo_stack`'s newest batch; batching (`_history.py`) merges only single-character
pure insertions/deletions inside 2 s, and `record` gives every multi-character edit an isolated
batch closed by a checkpoint — so the `checkpoint()` call before the replace covers the
single-character-proposal edge whatever preceded it. `tests/test_ai_inline.py` pins the
observable halves: one new batch, batch size exactly 1, and one `ctrl+z` restoring the
pre-apply text exactly.

**The key inventory** (performed *before* binding; instruments were scratch probes, now folded
into the suite): no `nhsd` module binds f5 (desktop `NhsdApp`/`WorkspaceScreen` own zero F-keys;
the editor's are f2/f8/f9/f5; the IDE's skip f5); 8.2.8's `TextArea.BINDINGS` do **not** bind it
— its f5 `select_word` is commented out, and four stale "TextArea binds f5/f6/f7" claims in
`view.py` (three binding comments and the module header) were corrected to the measured shape.
Pressing f5 in the editor window is inert headless; and over a **real pty** at `TERM=xterm` the
classic byte `ESC[15~` (xterm `kf5`) decodes to `f5` through the real `LinuxDriver` — the probe
named all of f4/f5/f6/f7/f10/f12 exactly — and with the product running, raw `ESC[15~` into a
live editor window opens the inline prompt, after which `esc` + typing proves the buffer took
keys back (`InlinePtyTest`, kept in the suite: painted, cancelled, terminal restored, exit 0).

**Measured latency on solaris, live Ollama (stated as measured, 2026-12-05, `think:false`,
`num_predict 1024`, one ~30-character framed ask):** `qwen3.5:0.8b` — cold (model explicitly
stopped first) **10.4 s**, warm repeats **4.0 s / 7.2 s**; `qwen3.5:2b` — cold **40.0 s** (the
model-load share §0c measured at ~43 s is why the chat ceiling is 300 s; it still lands inside
this door's 60 s), warm **6.7 s / 6.4 s**. All six replies were **bare code — no fences** this
run: the shipped `inline_instruction` did its job on these models, while `extract_replacement`
remains the seam the brief demands (small models fence often enough that assuming it is the
design, and the overlay tests pin every shape). A 2B cold start is within the bound but at
~40 s the 60 s ceiling is correctly *tight* for first-touch-after-evict asks — the exact case
the "it may be loading; try again" line exists for, and the second ask warm answers in seconds.
Cloud models join later through the same base URL without touching any of this.

**Deviations and dispositions.** (1) f4→f5 — owner ruling on measured evidence, above. (2) the
shared timeout stays 300 s and the inline bound is separate — owner ruling, §0c's rationale
stands, pinned by `test_chat_request_keeps_the_three_hundred_second_bound`. (3) the B1 chat body
grew `options.num_predict` — authorised; `test_chat_body_is_the_pinned_minimal_shape` extended
in place, no guard weakened. (4) the editor **menubar** AI item is chunk B's (the concurrent
builder owns that file region); this chunk exposes exactly one entry point for it —
`EditorView.action_inline_ai` — and the README's key table carries the f5 line meanwhile. (5)
`_close_ai_panel` previously cancelled *every* worker whose group began `editor-ai`, which would
have silently killed an in-flight inline request when the chat panel closed; it now matches its
two own groups exactly — a prefix-collision bug class this chunk introduced and closed the same
day. (6) no new session field, no new signal, no new dependency (`difflib`/`hashlib` are
stdlib), no app-to-app import, editor still three files.

**Tests.** `tests/test_ai_inline.py` (47): context rule × selection/collapsed/clamps/zero-radius,
cap × length/coordinate-agreement/newline-edge, extraction × fenced/bare/prose+fence/unclosed/
empty/multiline, pin × text/range/buffer/anywhere-in-document drift, the transport × both bodies
carry `options.num_predict`, the 60 s bound is real (spied timeout **and** a stalled socket),
chat keeps 300 s, disabled/empty/oversized refuse before the wire, nothing raises; the overlay ×
painted range/diff, a/r/esc answers, focus-off-the-TextArea + printables-cannot-type, control
codes never paint and tabs do; the desktop × f5 binding+hint, prompt-esc sends nothing, empty
target declines, selection/collapsed flows on the wire, settings move the next ask without
restart, no-apply-without-`a`, one-undo apply + dirty, pin-refusal notification names the fix,
reject/cancel no-ops, window-close and buffer-switch drop the answer, `q` cannot leave through
the review, one in-flight request, fenced answers land as code, unreachable/timeout notes; the
pty × `ESC[15~` end-to-end. Plus: `tests/test_settings.py` +4 (`AiSectionTest`: defaults, both
bound tables, the instruction shape + round-trip), `tests/test_settings_app.py` three AI
assertions extended by name (rows ×2, group headings), and `tests/test_ai.py`'s pinned body
extended as above. The partition test passes unmodified, as the ruling required. Targeted
totals on the final tree: the six touched/regression-adjacent files **325 OK**; the wider
neighbourhood batch (editor/IDE/apps/session/CLI/version/spellcheck included) **516 OK
(skipped=1)**; the full suite awaits the owner's idle-box go-ahead (expected 2167 + 51).

**Full-suite runs of the same day (recorded per ruling):** the gated run came back
`Ran 2218 tests in 3831.372s — FAILED (errors=1, skipped=1)` — the single error is the
`tests/test_wm.py` harness `MountError` race (window layer not yet mounted when
`open_window` awaits), solo-verified green (`Ran 94, OK`) on an idle box, unrelated to any
file this chunk touched. It is recorded, marked UNFIXED, and left to the test-harness lane:
see `architecture/development-notes.md` (2026-12-05, "the test_wm window-mount race under
suite load"). The owner-ruled idle re-run (Ollama owner-stopped, one clean pass) came back
**`Ran 2218 tests in 3797.551s — OK (skipped=4)`**: the race did not recur; the skips are
the live AI class's three per-method skips (server down, reason recorded by design) plus
the pre-existing `test_version` source skip.

---

## 0g. Phase E implementation record (2026-12-05): the right-docked AI region, the blank-control fix, the retired modals

**What shipped.** One region, two modes: `widgets/ai_region.py` — a `Vertical` docked RIGHT of
the editor text inside a new `#editor-main` band (`Horizontal(area, region)`; status and hint
keep their rows below both). `f5` opens/switches to **inline** mode, `f9` to **chat**; the
same key closes, `esc` closes while the region holds the keyboard, and switching cancels the
other mode's in-flight worker by EXACT group (`editor-ai`, `editor-ai-status`,
`editor-ai-inline` — never a prefix; the B2 lesson stays learned). Chat mode hosts the
unchanged `AiChatPanel` instance (its messages, busy latch, `Insert`-at-cursor seam and one-
undo behaviour are B1's, relocated — the panel is now a permanent child, and the mode latch
replaced B1's "panel was destroyed" identity gates honestly). Inline mode answers the retired
prompt+modal flow with three rows at the top of the same column — an instruction `Input`
(Enter sends, blank never posts), a one-line status (thinking / the typed failure / the
decision word), then the `difflib` unified diff in-region with whole-labelled
`Apply`/`Reject` buttons plus `a`/`r` priority bindings on the region. **Every B2 invariant
crossed unchanged and is now pinned here:** capture at SEND time (selection exact, collapsed
cursor ± `ai.inline_context_lines`, the 4000-char cut taking the end coordinate with it), the
revision pin re-checked at apply with refusal-by-notification, the one-undoable
`history.checkpoint()` + `TextArea.replace` apply through the same host-side door, the
`options.num_predict` body, the 60 s inline bound, worker-drop on window close / mode switch
/ buffer move, data-not-instructions at every step. `services/ai.py`'s request logic was not
touched by this chunk (the constraint held literally: `git diff` shows zero changes to it).

**The blank-control finding, measured before fixed.** The owner's screenshot said: narrow
window → AI controls with no visible labels. Reproduced headless (real desktop, window
resized, post-answer states, ancestor-clipped strip rendering) and the cause is structural in
`AiChatPanel`'s own CSS: `#ai-buttons { height: 1 }` — a one-row band for Textual's
`Button`, which is a THREE-row box (block borders above and below, label centred). B1's
below-dock happened to paint the label row in common sizes and clip it in others; docked at
full height, one measured configuration (100-col screen, tiled window) showed the chat body
painting note + prompt while the buttons fell into the one-row band's overflow — the
unlabeled-highlight the screenshot caught. The fix is at the source (B1's widget, whose
BEHAVIOUR is untouched): `#ai-buttons { height: 3 }`, the panel body minimum 7 → 8 rows, and
the same full-box reservation on the region's own inline buttons. The rule, pinned by a
sweep test at every width the floors admit: a control either paints its label whole or does
not appear. The region's fixed `REGION_COLS = 40` is why this is now structural, not lucky:
two 16-column buttons plus the margin is 33 ≤ 38 usable, at every admitted size.
**AI-4 amendment (2026-12-30), same shape as §0l's.** That figure is now `REGION_MIN_COLS` and it
is the dock's **floor**, not its width: the region wears `width: 35%` with `min-width: 40`, so a
wider window is a wider dock. The sentence above stays true — 33 ≤ 38 is the worst case, which is
the floor — and the blank-control rule now has to survive the OTHER end too, which is why
`RegionLabelsTest.SWEEP` gained a 200-column rung (dock 69). See **§0n**.

**The floor, derived (proposed, not silently added).** Opening requires view content ≥
`AI_REGION_MIN_COLS × AI_REGION_MIN_ROWS` = **(72, 14)**: the dock's 40 columns plus the
WM's own window minimum of 32 (`wm/geometry.MINIMUM_SIZE[0]`, §14's 32×8 — restated in the
view as `_WM_MIN_COLS` because apps must not import the WM at scale, the pair pinned equal by
`test_the_floor_arithmetic_matches_its_two_sources`), and the inline body's 12 rows (its
whole button box included) plus the status+hint pair. Below it: one notification naming the
fix, the layout untouched — the same decline posture B1 established. At the 80×24 desktop
floor a near-maximised window (78 content columns) docks; no settings key was added (the
brief's allowance was not needed — a floor is a constant, not a preference).
**AI-4 note:** 72 is still the number and it is still a FLOOR — the sum of the two minimums.
What changed is that the dock's own width above it is proportional, so the window that opens the
dock is the smallest one it can appear in, not the size it stays (`§0n`).

**Two product defects the new harness caught, both fixed here:**

1. **The settle race (P6 machinery, measured)**: `Changed` is handled by the VIEW's pump
   (`on_text_area_changed` flips `dirty`), but the post-load settle chained only on the
   AREA's queue — with a single-chunk feed the settle could run BEFORE the last bubbled
   `Changed`, leaving a freshly-opened buffer lying "modified". `_load_into_area` now chains
   through both pumps (`area.call_later(lambda: self.call_later(_load_settled))`); the region
   suite's base helper waits on the honest condition (`opens + not loading + not dirty`) and
   `test_opening_always_lands_clean` pins both the first open and a reopen over a second file.
2. **The busy-latch race**: the region's second-Enter guard read a latch the VIEW set only
   when it processed the first `InlineSent` — two rapid Enters could both pass before the
   view turned around (token/entry gates kept the BUFFER safe, but "one in flight" was queue
   luck). The region now latches synchronously AT SEND (`on_input_submitted` sets
   `_busy_inline` before posting), and the view releases it on every decline path.

**Retired.** The inline `PromptScreen` flow and the fullscreen `AiReviewScreen` are gone from
the editor (task 6). `nhsd/widgets/ai_review.py` was DELETED, not parked: §2's rule is that a
file exists when a phase needs it, and after E it had zero consumers — the IDE port will
reuse the REGION (same widgets-layer seat, same reason `AiChatPanel` sits here), so the
reusable pieces (the styled `_diff_body`, the tabs-visible `_safe_line`, the 200-row honesty
cap) moved to `ai_region.py` where a consumer exists. `tests/test_ai_inline.py` kept its pure
classes (25 tests, untouched math) and its surface classes moved to the new suite under their
E names. `quit_veto` retired with the modal — the dock is not a screen, and the desktop's `q`
semantics inside it are the plain window's (focused field absorbs, otherwise it is `q`).

**Real-pty proof kept and extended.** `RegionPtyTest` drives the raw `ESC[15~` / `ESC[20~`
through the real driver: f5 opens the inline region (fresh "AI inline edit" paint), f9
switches to chat ("Insert"/"Clear" paint), esc closes, the palette answers afterwards, the
session exits 0, termios restored — and it re-earned the §0 P4 byte-stream lesson: the
diff-repaint writes the placeholder in split cell-runs, so a naive needle search misses
painted words; the assertion strips escape sequences before matching, and the strip helper's
docstring says why.

**Deviations.** (1) `AiChatPanel`'s CSS/floor constants changed (7 → 8 rows, button row 3) —
the brief's "behaviour unchanged" refers to its messages/seam/lifecycle; the row height is
the defect this chunk exists to fix, recorded above. (2) `opens == 1` was never a full settle —
the harnesses now wait for the settled state; no product promise changed. (3) the region
latches busy at send, not at adopt — a strict tightening of "one in flight". (4) The IDE
still has no AI surface (unchanged lane); the menubar chunk still owns its door —
`action_inline_ai`/`action_toggle_ai` are both exported view actions.

**Tests.** `tests/test_ai_region.py` (26): floor arithmetic vs both sources, refusal at the
desktop minimum with the untouched-layout proof, height floor, no-vertical-squeeze, shrink-
while-open closes-not-crushes, both switch directions cancel the exact other group, same-key
toggle, esc-closes-and-stops, close wipes both doors, open-always-lands-clean, send-time
capture, framed send with the 60 s bound and `options.num_predict`, apply-by-key and
apply-by-button sharing one handler (and reject's), one-undo + dirty, pin refusal naming the
re-invoke, `a`-in-the-field-types-a-letter, timeout/unreachable notes, editor alive
mid-request with the one-send guarantee, the chat `Insert` seam + one undo, the label sweep
at every admitted width (buttons, field placeholder, mode head — all whole), the full-box
button row, and the pty leg for both keys. B1's suite (test_ai) and the settings LIVE test
were ported to the region contract (mode gates, dock layout, floor wording) — extended by
name, none deleted, none weakened.

## 0h. Phase F implementation record (2026-12-06): the close-focus defect, the shared hand-back, the decision caret, the variant audit

**The report and the measured mechanism.** Owner-measured on the live app: f9 opens chat, f9
closes it — and the window is DEAD: the border still paints active, but f9 does nothing, typing
does nothing. Closing INLINE with f5 did not show it. Reproduced headless (real desktop,
`tmp_repro/repro_chunkf.py`) and traced with a `Screen.set_focus` stack probe
(`repro_chunkf_stack.py`): both close doors run the same `_close_region()`; the asymmetry is in
Textual 8.2.8 itself. Hiding a subtree that HOLDS the focused widget fires `Widget._on_hide` →
`blur()` → `Screen._reset_focus` (widget.py:4844/4609), whose rescue — the focused widget is no
longer in `focus_chain` (hidden widgets never are) — picks an accident of the DOM: the chat
prompt's only siblings are `Static`s and a non-focusable `Horizontal`, so `_reset_focus` ends in
`set_focus(None)` (screen.py:1057); with `focused is None` the screen's binding chain is
`(Screen, App)` ONLY — the view's f5/f9 leave every chain and `App` forwards keys to
`self.focused or self.screen`, so NOTHING reaches the window. The border keeps painting active
because that is `Window.set_active` WM bookkeeping, not Textual focus. Closing inline instead
parked the keyboard on the hidden `VerticalScroll#region-diff` (`visible_siblings` checks the
sibling's own `display`, never its ancestors'), where toggle keys still bubbled but printables
died — half-dead, not measured by the owner because the f5 leg still answered the key. The same
probe also caught `AiChatPanel.on_mount` focusing the prompt while the dock is hidden (E made the
panel a permanent child; the mount focus is B1 below-dock residue).

**The fix is one shared restore, run BEFORE the surgery.** `EditorView._hand_back_keyboard()`
holds the view's only synchronous `screen.set_focus(` — the keyboard goes to the text input
first, so every `_on_hide`/`_reset_focus` afterwards is a no-op (`focused` is outside the hidden
subtree) — and every path that hides a region body calls it: `_close_region` (toggle key, esc,
floor-shrink), `_open_region` (a switch hides the OLD body; B1's open rule keeps landing the
keyboard on the NEW mode's field afterwards), `_apply_inline_proposal`, `_reject_inline_proposal`.
A structural pin (`test_the_restore_is_one_shared_path_not_two_copies`) counts the `.screen.set_focus(`
occurrences in the view's source so a second hand-rolled restore fails a test, not a user's
keyboard. The mount focus now applies only when the panel is actually on screen
(`AiChatPanel._on_screen`).

**The decision caret (owner ruling: continuous flow), pinned three ways.**
`_InlineEntry` carries `cursor`, captured at SEND time in the same breath as the revision pin.
After a successful Apply the caret is at the END of the applied edit — `_edit_end_location`
computes it (row + newline count, last line's length; character coordinates, multibyte-safe like
the insert seam) and the view moves there unless `replace` already landed it (measured: 8.2.8
does, single- and multi-line) — and the keyboard is in the text with it. Reject and a plain close
restore the capture point exactly; the restore is guarded to move nothing when the user never
moved the caret (so no history checkpoint on the common path, and the one-undo invariant is
byte-identical). No capture, no touch: an open/close pair moves nothing (`test_open_and_close_
never_touch_a_never_captured_cursor`).

**The variant audit.** `#region-apply` moves from `success` to `primary` — the variant chat's
`Insert` wears: Apply and Insert are the same decision class (put the model's text into the
buffer), `Reject`/`Clear` stay `default`. No region control carries a bespoke colour (pinned: no
hex/`rgb(` in either widget's CSS; the diff's `green`/`red`/`cyan` are Textual/Rich palette
style NAMES on the diff text, §0g's renderer, unchanged).

**Tests (the missing class, named).** `tests/test_ai_region.py` 26 → **41**:
`RegionKeyboardSurvivalTest` — the owner's f9 repro (f9, f9, f9-again and printables), the f5
half, esc from both modes, the floor-shrink door, the switch direction, the hidden-panel-never-
focused-at-mount pin, and the one-shared-path structural pin; `RegionDecisionCursorTest` —
caret-at-end after apply (single- and multi-line), caret-at-capture after reject and after a
plain close, untouched on a never-captured open/close; `RegionThemeVariantsTest` — Apply==Insert
variant, no hardcoded colours. `RegionPtyTest.test_the_f9_f9_f9_repro_survives_the_real_wire`
carries the repro itself over the wire (`ESC[20~` × 3 repaints the chat body; `QZ` after the
close paints in the document; clean exit) — measured FAILING pre-fix (23.1 s run, the reopen
leg), green post-fix. The headless replay of the defect (restore neutered) fails 8 of the 12
survival/cursor cases verbatim. All B1/B2/E invariants (pin, one-undo, timeouts, `num_predict`,
exact-group cancel) crossed untouched; `services/ai.py` still has zero changes.

**Deviations.** (1) The brief's task-2 wording could read "a MODE SWITCH ends with focus on the
text input"; the shipped reading is *the switch shares the restore* (so the hide cannot park the
keyboard) and B1's open rule then lands the keyboard on the NEW mode's field — ending on the text
input would force a click before typing an instruction, which is the very "click needed" posture
this chunk exists to retire. (2) Reject also hands the keyboard to the text (with the region
staying open on its status line): after a decision the region holds nothing the keyboard is for,
and the caret rule's twin half — an unfocused-but-visible field — keeps its tab/click posture by
design (§0g's `show_proposal` comment). (3) `AiChatPanel.on_mount` keeps its focus call but
gated to an on-screen panel — a non-dock host (the future IDE pane) that mounts the panel
visibly still gets B1's rule.

## 0i. Menu bar record (2026-12-06): the AI doors gain a mouse-and-menu surface, zero behaviour change

The editor **menu bar** chunk (full record: `architecture/development-notes.md` 2026-12-06,
`CHANGELOG.md`) adds a second, non-AI surface: a one-row `File / Edit / View / AI` strip with
`f12` as its door. It touches **no** AI behaviour and **no** invariant of this lane — the
`AI` menu's two entries, *Inline edit* and *AI chat*, call the very same exported view actions
the chunk record left for it (§0f deviation 3: "the menubar AI item belongs to the menubar
builder — this chunk exposes exactly one entry point for it, `EditorView.action_inline_ai`"; §0g
deviation 4: "the menubar chunk still owns its door — `action_inline_ai`/`action_toggle_ai` are
both exported view actions"). This chunk is that builder, and it consumed those two doors with
zero changes to `services/ai.py`, the region, the worker groups, the pin, or the floors' AI
half.

Two user-visible facts changed, both honest:

* The inline/chat region is now reachable by mouse and menu (`AI ▸ Inline edit` = `f5`,
  `AI ▸ AI chat` = `f9`), same toggles, same close-and-hand-back discipline (chunk F's one
  shared restore runs before the sheet goes dark; opening a menu closes an open sheet first,
  so no overlay ever floats over a dock move).
* The sheet's key column is *derived* from the live `EditorView.BINDINGS` table, so the AI
  entries advertise exactly the `f5`/`f9` the app actually binds — the §0f/§0g doors now have
  a menu face that cannot drift from the chord.

No new settings keys, no service or transport change, no new file under `apps/editor/` (the
widget lives in `nhsd/widgets/menubar.py` on the `ai_region.py` seat), and the region's own
focus/cursor rules are re-pinned unchanged by `tests/test_ai_region.py`.

---

## 0j. Chunk AI-1 implementation record (2026-12-18): the second dialect — OpenAI-compatible endpoints

**What this chunk is.** One field and one branch. `AiSettings` gains `protocol`, `services/ai.py`
learns the OpenAI-compatible request/response shape behind the doors it already had, and the
`api_key` reservation flipped the way it was declared to. Everything else in §§0c–0i crossed
unchanged: one endpoint, one active model, one transport, no provider list, no streaming, no
history, no cloud defaults.

**What shipped.**

* `nhsd/settings.py` — `AI_PROTOCOL_DEFAULT` / `AI_PROTOCOL_OPENAI` / `AI_PROTOCOLS`
  (`("ollama", "openai")`, declared before the section so the dataclass default IS the table's first
  word — the `AI_DEFAULT_BASE_URL` single-source rule), and
  `AiSettings.protocol: str = AI_PROTOCOL_DEFAULT`. Validation is the closed-vocabulary door every
  other enum on this desktop uses — `_one_of`, verbatim `shell.layout` — so anything else (case,
  spacing, `azure-openai`, `vllm`, `null`) is refused with **one** line naming the whole set, and the
  shipped default keeps the desktop working. `_ai_base_url` was **not touched**: what a second dialect
  changes is the path and the body, never the shape of an origin, and credentials in a URL stay
  refused outright (§9). The section's docstring now states what `api_key` does, because it does
  something.
* `nhsd/services/ai.py` — the dialect is read from the live section per request (`_is_openai`,
  exact-word comparison so the service answers exactly what `validate` would have left), and it moves
  **four** things and nothing else: the discovery path (`/api/tags` → `/v1/models`), the completion
  path (`/api/chat` → `/v1/chat/completions`), the body (`max_tokens` from the same clamped
  `ai.num_predict`; `think` and `options` are **not sent** — they are Ollama keys and a strict
  OpenAI server rejects unknown fields), and the reader (`choices[0].message.content` only; `usage`,
  `finish_reason`, a `reasoning` field and a second choice are ignored, and a `delta` is not a
  `message`). `chat` and `inline_edit` both keep their existing timeouts, caps, typed-error set and
  refusal-before-the-wire order; `_request`/`_call` are still the only doors, so there is **no second
  HTTP path** — the module gained a shape, not a stack.
* **The bearer token.** `_request` adds `Authorization: Bearer <api_key>` when, and only when, the
  dialect is `openai` **and** the key is a non-empty string. `None`, `""` and `"   "` send no header
  at all (not an empty one). On the `ollama` dialect the header is still never built — B1's
  `test_no_authorization_header_is_ever_built` stands exactly as written, and the new tests carry the
  other half. The token never reaches a log line, an `AiError` detail or `origin()`; the only
  exception text ever reported is still a type name.
* `apps/settings/categories.py` + `apps/settings/view.py` — the Endpoint group is now
  `ai.base_url, ai.protocol, ai.model, ai.api_key`, all four LIVE (the transport reads the live
  section per request). `ai.protocol` is a two-choice **cycle** row (`options = AI_PROTOCOLS`, the
  `shell.layout` mechanism — a closed table, not a discovery: nothing on the network decides which
  shape a server speaks). `ai.api_key` **left `RESERVED_PANEL_FIELDS`**: the exemption was declared to
  flip exactly this way ("reserved shape for a later provider-auth phase"), the consumer landed, and
  the coverage pin moved from four members to three by equality. The panel has no masked-entry control
  and **no widget was invented**, so the token is an ordinary string row — visible in the Value cell
  and the prompt placeholder. That is the honest shape of "a knob with a consumer" here; §9's posture
  survives because nothing writes the field for the user, the presets doors still refuse the pair in
  **and** out, and the wizard still refuses to offer it.
* `tools/wizard.py` — the schema mirror grew in lockstep (owner ruling 1, below): `ai.protocol` joins
  the `ai` page as a plain `str` entry, not a `choice` (that overlay is theme-discovery-only, W-R2,
  and this chunk does not generalise it).

**The bounds, restated for the new paths.** AI-1 invented **no new number**. Every bound §0c and §0f
chose is a property of the request, not of the dialect, and the tests patch the same constants on
both paths:

| path | bound | value | why it did not move |
|---|---|---|---|
| `GET /v1/models` | `STATUS_TIMEOUT_SECONDS` | 2.0 s | same question, same cost: a server that is up answers a model list in milliseconds and a closed port refuses instantly; the cap exists only for a wedged listener. |
| `POST /v1/chat/completions` (chat) | `REQUEST_TIMEOUT_SECONDS` | 300.0 s | a non-streaming completion holds the socket until the whole answer exists on either dialect; §0c's measured cold-load facts are about the model, not the wire format. |
| `POST /v1/chat/completions` (inline) | `INLINE_REQUEST_TIMEOUT_SECONDS` | 60.0 s | the inline door's own ceiling, unchanged by the body shape (§0f's reasoning still holds). |
| both bodies | `MAX_PROMPT_CHARS` | 8 192 | the same messages array is what gets framed; the cap is on the text, which AI-1 did not alter. Refused before the wire. |
| both replies | `MAX_RESPONSE_CHARS` | 16 384 | truncation stays reported (`truncated=True`) on either shape. |
| every response | `MAX_RESPONSE_BYTES` | 128 KiB | a flooding or chatty server bounds our memory the same way; a body past the cap is unparsable JSON and lands as `BAD_RESPONSE`. |
| both bodies | `max_tokens` ← `ai.num_predict` | 64–8192, default 1024 | the same `_clamped_num_predict` result, spelled `options.num_predict` on Ollama and `max_tokens` on OpenAI. |

**Owner rulings received (2026-12-18, before the code was written).** Two questions were stopped and
ruled rather than guessed:

1. **The wizard mirror.** A schema field addition breaks `tests/test_wizard.py`'s declared drift
   guard, which says a growing schema must grow the mirror. Ruling: grow it in lockstep, paint
   `ai.protocol` as a plain `str` entry (not the theme-only `choice` overlay), keep `ai.api_key`
   EXCLUDED unchanged, retarget every stale count by name in the W1/BM3 voice (62→63 fields, 57→58
   offered knobs), and add one case proving the field round-trips through the wizard's write path —
   the guard pattern, not the count, is what matters.
2. **`stream` on the OpenAI body.** Ruling: send `"stream": false` explicitly (matching B1's existing
   explicitness on the Ollama body), pinned literally alongside `max_tokens` and the absence of
   `think`/`options`; and do **not** rely on the flag alone — add an adversarial fixture whose server
   ignores it and answers `text/event-stream` anyway, proving the reply degrades to `BAD_RESPONSE`
   with one honest status line, no crash and no partial paint. Non-streaming is a request we make
   **and** a response we validate.

**What AI-1 does NOT do, plainly.** **No streaming** — the request asks for one complete answer and a
server that streams instead is a typed failure, not a feature. **No conversation history**, no context
management, no token counting: still one stateless ask per door, one system message on the inline path
only. **No cloud defaults** — `enabled` still ships False, `base_url` still ships
`http://127.0.0.1:11434`, `protocol` still ships `ollama`, and `api_key` still ships `None`; a hosted
endpoint is reachable only because the user typed an https URL and a token himself. **No provider
list, no per-task model, no second endpoint, no second transport** — `protocol` selects a wire shape
for the one endpoint that already exists, and a third word is a typo, not a vendor. No new dependency
(`urllib.request` already speaks https), no masked-entry widget, no streaming renderer, no retry, no
proxy support, no embeddings, no tool calling, no IDE wiring.

**Recorded limits (stated, not hidden).** (1) A server's nested OpenAI error object
(`{"error": {"message": …}}`) is **not** parsed — only Ollama's string shape is — so a remote 404
names the code, not the vendor's sentence; the `model_missing` *kind*, which is what the panel's one
line is built from, is identical on both dialects. (2) The `ai.api_key` row is a plain string row: the
token is visible on screen while it is typed and afterwards. (3) Nothing exercises a *live*
OpenAI-compatible server: none exists on this box, so the dialect is proven on the exact wire (fake
openers) and on real loopback sockets (the streaming liar), and a real vLLM / LM Studio handshake
stays the owner's hand-verification. (4) `finish_reason: "length"` is ignored — the desktop's own caps
are what bound an answer, and `truncated` already says so.

**Deviations from the brief, and why.** (1) `tools/wizard.py` and `tests/test_wizard.py` are not in the
brief's file list; the schema-drift guard made them unavoidable, and the owner ruled the lockstep
route above. (2) `nhsd/services/presets.py`'s `ai.api_key` refusal **reason string** was reworded —
the rule, the refusal and every test are untouched; only the clause "the field stays reserved and
unread until its provider-auth phase" became false the moment the field became a header, and that
sentence is shown verbatim in a user-facing report. (3) `README.md`'s AI paragraphs carried the same
two stale claims ("local Ollama only", "no auth header is ever sent") and were corrected in place.
(4) The OpenAI body sends `"stream": false` explicitly (ruling 2), which the brief's wording left open.

**Tests.** `tests/test_ai.py` gains `OpenaiDialectTest` (27) and `StreamingServerTest` (1):
`/v1/models` discovery on the exact URL and method with no body, the Ollama tag list *rejected* as a
model list on this dialect, `data[].id` skipping unusable entries, empty-list-is-a-real-answer, the
reachable/model_missing pair, the pinned chat body (four keys, `think`/`options` absent), `max_tokens`
carrying the clamped bound, `choices[0].message.content` verbatim with unknown fields ignored, six
wrong shapes as `BAD_RESPONSE` with nothing painted, the inline round trip through the same door under
the inline bound, the four pre-wire refusals touching no socket, the bearer header byte-exact when set
(on both paths) and absent for `None`/`""`/`"   "`, the Ollama dialect still never sending it, the
token absent from every log line and error detail, credentials still refused in the URL, 404 →
`model_missing`, the other typed errors mapping identically, the 128 KiB read cap on this dialect too,
`enabled=False` blocking **all** network on both dialects across all four doors, the default dialect's
body pinned byte-for-byte against B1's original, a hand-built section that skipped `validate` speaking
Ollama for all seven near-miss spellings, and the validate/degrade table (nine stored values, one
warning line each, plus the override round trip and the null degrade). `StreamingServerTest` runs a
real loopback `text/event-stream` server, asserts the request asked for `"stream": false` on the wire,
then that the answer degrades to one clipped `BAD_RESPONSE` line with no partial paint — and that
discovery on the same liar is a typed failure, not a half-list. Plus: `tests/test_settings_app.py` —
the AI refs tuple pinned to eight rows in group order, the exemption set pinned by equality at three
members, `ai.protocol`/`ai.api_key` tagged LIVE, a new row-shape test (the cycle is `AI_PROTOCOLS` in
reset order, the key row is plain text with no options, and the model cycler's tuple is identical on
either dialect), the desktop pane test extended to eight rows with a real `enter` cycling
`ollama → openai` and a typed token persisting through the one apply path, and the 46×13 resilience
pin grown to the same eight; `tests/test_wizard.py` — the two count pins retargeted by name plus the
new write-path round trip. `tests/test_ai.py`'s B1 classes, `tests/test_ai_inline.py` and
`tests/test_ai_region.py` were not modified and still pass: the shipped dialect is the old wire, byte
for byte.

---

## 0k. Chunk AI-2 implementation record (2026-12-19): multiline composers, the `ctrl+g` send door, the f9 scroll parity, panel identity

**What this chunk is.** The owner's four hand-verify findings from AI-1, in order, plus the
paste-honesty clause: (1) both composers become multiline, (2) a new send chord replaces Enter
(owner-ruled after a full key inventory), (3) the f9 answer finally scrolls like the f5 diff,
(4) the two doors name themselves. No schema field moved, `nhsd/app.py` was not touched,
`services/ai.py` has zero changes, and `OllamaLiveTest` stands untouched.

**The five ground rules, as built.** (A) both widgets changed — `ai_chat.py` (f9) and
`ai_region.py` (f5), plus a new shared `widgets/ai_composer.py`. (B) the f9 answer was a plain
`Static` and never could scroll (capability, not bindings — confirmed at the source); the fix
wraps it in a `VerticalScroll` subclass, it is NOT a `TextArea` (whose `pageup/pagedown` are
cursor moves and would fight the scroll door). (C) every row constant moved by name (tables
below), `CHROME_ROWS` untouched, `REGION_COLS` unchanged. (D) the focused composer consumes the
`TextArea` table — including **f6/f7** — and the doors' `f5`/`f9`/`f12`/`escape` are proven to
bubble from inside it, headless AND over a real pty. (E) `AiChatPanel.Submitted(prompt)` and
`AiRegion.InlineSent(instruction)` keep their signatures and semantics (non-blank gate,
one-in-flight, the region's synchronous send-time latch); the view's handlers did not move.

**1. Multiline composers.** `AiComposer(TextArea)`: the brief's "2-3 visible rows", RULED at
**2 content rows** (owner ruling, after this chunk STOPped with the row arithmetic — see the
floor section). The root cause was measured at the venv source: 8.2.8's `Input._on_paste` keeps
only `event.text.splitlines()[0]` — a pasted multiline ask was silently truncated at the first
newline, in BOTH doors. `TextArea._on_paste` inserts the whole text; a paste taller than the box
posts `Pasted(lines, chars)` and each door says so on its own one-line machinery (the panel's
note line, kind `pasted`; the region's status line): *"pasted {lines} lines · ctrl+g sends all"*.

> **AI-3 correction (2026-12-20), both halves of that sentence.** The insert was in fact landing
> **TWICE** per paste: `AiComposer._on_paste` called `await super()._on_paste(event)`, and 8.2.8's
> `MessagePump._get_dispatch_methods` already dispatches `_on_paste` from every MRO class that
> defines it, so the base handler ran once as the framework's own handler and once more through
> the explicit `super()`. And the line count was `event.text.count("\n") + 1`, which reads a bare-CR
> paste (Windows Terminal's measured shape) as ONE line — so the note never posted there at all.
> Both are fixed and pinned in `widgets/ai_composer.py`; see **§0l**. The paste tests as written
> could not see either defect, because they called the handler directly — §0l records the method
> change.
`Enter` inserts a newline — pinned as a NEGATIVE on both doors, headless and raw-CR over the pty
(the BM2 pattern). `soft_wrap=True` is display-only; the buffer stays verbatim (pinned: the
newlined instruction reaches the framed request body byte-intact).

**2. The send chord — `ctrl+g`, owner-ruled (2026-12-19) after the inventory.** The claimed set
at `266fd34`: `NhsdApp` `q` (priority); Textual `App` `ctrl+q`/`ctrl+c`; `WorkspaceScreen`
`tab`/`shift+tab`/`ctrl+w`/`ctrl+n`/`ctrl+pageup`/`ctrl+pagedown`/`ctrl+t`/`question_mark`/
`ctrl+r`/`ctrl+delete`/`ctrl+shift+{home,pageup,pagedown,up,down,end}`; `EditorView`
`ctrl+{w,s,shift+s,j,o,x,f,underscore,right_square_bracket,circumflex_accent,end,home}` +
`f2/f5/f8/f9/f12` + `escape`; `AiRegion` `a/r/escape` (priority); `MenuBar`
arrows/`enter`/`esc` (priority, sheet only); dialogs `enter/y/n/esc` (priority); `TextArea` its
32-row table; `Screen` `tab/shift+tab/ctrl+c`; the keymap fixed set `q/ctrl+q/escape/ctrl+p` and
the refused Enter-family `ctrl+h/i/j/m`. Modified Enter does not exist on the classic wire (C2
deferred it; BM2's raw-CR negative stands). Candidates presented: `ctrl+g`, `ctrl+l`,
`ctrl+backslash`, `insert`, `f3`, `f10`, `ctrl+@`. **`ctrl+backslash` was REJECTED on the
owner's measurement**: 0x1C is the pty default VQUIT (`tcgetattr` cc[VQUIT]) and
`apps/terminal/surface.py` deliberately encodes it for children — *a termios special is invisible
to any BINDINGS-table enumeration; the next key inventory must check `tcgetattr` too* (recorded
rule). `ctrl+b` self-disqualified: the product's own `run-tmux` wrapper uses tmux, whose default
prefix swallows 0x02 before the desktop sees it. The ruling: **`ctrl+g`** (0x07 BEL) —
decoder-named (`keys.py ControlG`, `_ansi_sequences.py` byte-mapped, no alias fold), claimed by
none of the tables above (bashrc's app-local `toggle_comment` is the only nhsd claim — the BM2
coexistence model), BM2 already pty-proved the raw byte reaches the shipped product, not
Enter-family, not flow control. Bound on the composer, **non-priority**: it answers ONLY while
the composer holds the keyboard. Negative legs pinned: document focused → nothing fires; modal
up → nothing sends behind it; a terminal CHILD receives raw 0x07/0x0C into a file (`cat >` over
a real pty — the desktop steals nothing, the BM2 reverse pattern). Key-help derivation (C4 R3
reads `table(NhsdApp, WorkspaceScreen)`): composer-local bindings are outside both tables —
`tests/test_wm.py` and `tests/test_survival.py` run green, no retarget needed. Discoverability
(owner condition 2): the composer's frame subtitle names the chord (`ctrl+g sends`, chat also
`ctrl+l scrolls`) — painted on the box's own border rows, no chrome rows — plus the README and
this record. The hint line was NOT touched (deviations).

**3. The f9 scroll parity.** `AiChatPanel` mounts `AiAnswerScroll(VerticalScroll)` around
`#ai-response` (the id and the `Static` inside are unchanged — every existing query works); the
class carries up/down/left/right/home/end/pageup/pagedown exactly like the f5 diff's container.
Focus door: **`ctrl+l`** (owner ruling, second choice with its own inventory proof — only bashrc
claims it app-local), bound NON-priority on the panel, toggling the keyboard composer↔answer
both ways. NOT tab (`shell/actions.py` binds tab/shift+tab to window cycling and `TextArea`'s
`tab_behavior="focus"` does not consume it — the chord is the desktop's even from the composer,
measured). NOT auto-focus (owner condition E: arrival feedback rides the note line —
`answered · ctrl+l scrolls`, only when the answer actually overflows the pane's content rows;
the keyboard stays where the user left it). The shield: `AiAnswerScroll.check_consume_key`
consumes printables (the terminal surface's contract, the vim-`:wq` precedent — a focused plain
scroll container hands the app's priority `q` to the keyboard, measured on 8.2.8) so `q` typed
in the answer area is inert; scoped to the CHAT answer ONLY because `screen._binding_chain`
removes consumed keys from every map in the chain — the same shield on the inline diff would
strip the region's priority `a`/`r` and silently kill Apply/Reject (owner condition B; pinned
structurally by `test_the_diff_is_not_the_shielded_pane` and behaviourally by E's apply-by-key
tests, unchanged). Focus is VISIBLE: `#ai-answer` carries `border: tall $border-blurred` →
`:focus` `border: tall $border` — the input affordance itself, theme tokens, no colour literals,
no layout shift. `escape`/`f5`/`f9`/`f12` still reach the view/region from inside the answer
area (chords carry no printable; the shield does not touch them) — pinned headless and over a
real pty. A fresh answer scrolls to its top (`scroll_home(animate=False)` — the animated home
leaves an asymptotic float residual, measured 8e-09, and a new answer's honest first frame is
its first line).

**4. Panel identity.** The f9 panel wears **`AI CHAT`** as `border_title` on a
`border: round $primary` frame — the repo's own pattern (`apps/ide`, `apps/system`,
`widgets/menubar`): paints on existing rules, never as a text row, theme tokens only (the
no-hardcoded-colour pin passes). The f5 door's identity rides its EXISTING head Static (`AI
inline edit · f5 closes`) — it already named itself; the owner's rule is no duplicate identity,
and the head also carries the review caption and the `f5 closes` hint, both kept verbatim. Why
the split is the honest row arithmetic: a frame on the inline body would cost two more rows on
top of a body that already governs the floor. The two doors are now distinguishable three ways:
the frame title vs the head line, the visible answer border, and the composer subtitles.

**The row budget — border-box, every constant named (ground rule C + owner rulings).**
Textual sizes widgets INCLUDING their borders (`wm/geometry.py:7`, "verified on 8.2.8", re-verified
this chunk by row-dump): a `border: tall` composer's `height: 4` is 2 border rows + 2 content rows,
the borders live INSIDE the declared height. This corrected an error in this chunk's own first
arithmetic (and in the brief's rule-C note): the composer was first counted 3 rows + a floor of 17;
measured, the honest shape is 2 content rows and a floor of 16, and the STOP-and-ASK caught it
before anything shipped.
| constant | was | now | why |
|---|---|---|---|
| `COMPOSER_ROWS` (new) | — | 2 | the ruled visible rows; box = 4 (border-box) |
| `AI_PANEL_MIN_ROWS` / `PANEL_ROWS` | 8 | 13 | frame 2 + note 1 + composer 4 + answer 3 (own borders inside, viewport ≥1) + buttons 3 |
| `REGION_INLINE_MIN_ROWS` | 12 | 13 | instruction 3 → 4 (the composer's +1) |
| `AI_REGION_MIN_ROWS` | 15 | 16 | derived (`13 + 2 + MENUBAR_ROWS`), not hand-set |
| `REGION_COLS`, `AI_PANEL_MIN_COLS`, `CHROME_ROWS`, `MINIMUM_SIZE` | — | unchanged | the composer takes no new columns; the WM budgets were not touched. **AI-4 (2026-12-30) moved the first two names, not the numbers:** `REGION_COLS` → `REGION_MIN_COLS` (still 40, now the dock's floor under `width: 35%`) and `AI_PANEL_MIN_COLS` 48 → 38 (the measured box the panel actually gets — the 48 was exported and read by nothing); `CHROME_ROWS` and `MINIMUM_SIZE` still untouched. §0n |
The window numbers, measured through the real chain: 80×24 desktop − 2 strips = 22 area rows;
the editor's DEFAULT 76×19 window → content 74×16; tiled → content 78×19. **16 == 16: the default
window meets the new floor with ZERO slack** — the dock still opens on first use (the registry
promise stands as written, no default change), and the equality is PINNED, not documented:
`RegionFloorsTest.test_the_default_editor_window_meets_the_floor_exactly` asserts
`default − CHROME_ROWS == AI_REGION_MIN_ROWS` arithmetically AND opens the doors on an
unresized default window behaviourally — the next row added to either body fails a test instead
of silently closing the dock (owner ruling). `RegionFloorsTest`'s arithmetic test grew a literal
`REGION_INLINE_MIN_ROWS == 13` pin; `RegionLabelsTest.SWEEP`'s first rung moved 18 → 19 outer
rows with the floor (same floor+chrome relationship); `test_the_inline_button_row_owns_a_whole_
button_box` with it. The width-refusal tests at 20 outer rows still refuse on WIDTH (content
17 ≥ 16) — verified. No rows were clawed from the diff viewport, the answer viewport, or the
button boxes (owner clause): the panes fit at the ruled shape, and if hand-verify finds them
cramped that is a named follow-up chunk.

**The integration facts this chunk measured (each now has a pin):**
* `Message` 8.2.8 has **no public `.sender`** — the repo already documents this at
  `apps/ide/view.py:1044`; `AiComposer.SendRequested`/`Pasted` carry their composer explicitly.
* `TextArea.Changed` **bubbles**: the composer's edits reached `EditorView.on_text_area_changed`
  and dirtied the DOCUMENT (caught by `test_closing_the_window_mid_request...`, which found
  `close_window` vetoed by the unsaved dialog the composer had created). The handler is now
  scoped `event.control is self.area` — the IDE's routing fact, same mechanism.
* `TextArea.render_line` is the DOCUMENT seam — the frame paints in the styles cache above it.
  The label sweep's `_visible_text` helper reads `render_lines` now (named retarget, strength
  kept; the same helper still works for Button/Static unchanged).
* `max_scroll_y` is stale inside the same handler that grew the content (measured); the arrival
  note compares the answer's lines against the pane's `content_region.height` instead.
* Bracketed paste on the wire is `ESC[200~ … ESC[201~` (the pty leg caught a malformed needle in
  this chunk's own test before it shipped).

**Test retargets (every one NAMED, none deleted, none weakened).** The brief's "UNCHANGED" list
could not be literally true where the harness pokes the composer widget itself: `test_ai.py`'s
f9-toggle tests (~1177/~1188) and the mode-switch tests query `#ai-prompt` as an `Input` and post
`Input.Submitted` — dead by construction once the prompt is a `TextArea`. Those sites were
retargeted as the SAME class the owner ruled for ~1197 (mechanical type/query/submit-path only;
every toggle/switch/repro ASSERTION unchanged), each carrying a comment. Sites: `test_ai.py`'s
surface query, the blank/busy gates, the submit test RENAMED `test_enter_submits_…` →
`test_send_key_submits_…` (the rename is the only name change in the suite arithmetic), the
click-refocus pin (~1197, the owner's named retarget), the five `Input.Submitted` posts;
`test_ai_region.py`'s `_send` helper (now presses the real chord — a stronger path than the old
posted message), the four chat-side posts, the sweep's field query (the label now rides the
frame, same needles), the mode-switch focus queries, `RegionFloorsTest`'s arithmetic docstring,
`RegionLabelsTest.SWEEP`, `test_menubar.py`'s geometry docstring (15 → 16 prose; its assertions
unchanged), and `test_registry.py`'s two floor docstrings (numbers re-derived; the "dock opens
on a default window" promise STANDS as written). Pins that stayed byte-identical: both original
`RegionPtyTest` methods, the f9-repro legs, the floor-refusal/height/shrink tests, the
decision-cursor and theme-variant classes, the hint-line tests, `tools/wizard.py` +
`tests/test_wizard.py` + `nhsd/settings.py` (untouched — no schema field; the mirror guard never
fired), `OllamaLiveTest`, `nhsd/app.py`.

**New pins (+25 tests; amended at certification).** `tests/test_ai.py` 76 → **88** (+12, 1 renamed): widget class —
enter-inserts-newline-never-submits, multiline paste lands intact + is announced, short paste not
announced, answer scroll keys, new-answer-at-top, `ctrl+l` both ways, the consume contract, the
frame labels; desktop class — the send is composer-only + modal-safe, the doors reach the view
from inside the composer, `q` in the answer area cannot quit the desktop, both doors name
themselves. `tests/test_ai_region.py` 41 → **54** (+13): the zero-slack default-window pin,
`RegionComposerTest` (5 — four at delivery, plus `test_composer_edits_never_dirty_the_document`
added in the AI-2-review round as deviation 7's pin), `RegionAnswerScrollTest` (3), the survival
tour from the answer area (1), and three new pty legs (the multiline composer + send byte + f12-from-composer + `AI CHAT`
on the wire; the scroll door + q-shield against a test-owned LOOPBACK endpoint; the terminal-child
reverse pin for both raw bytes). `tests/test_menubar.py` 33 → 33 (docstring only).

**Deviations.** (1) The hint line (`HINT`, view.py) was NOT extended and `test_menubar.py`'s hint
pins were not touched — the brief allows "leave both and say why": the line already runs ~200
columns and CLIPS at the 78-column desktop-minimum window (the AI doors sit in the clipped tail),
so appending more tokens would deepen a line nobody at the floor can read; the ruled
discoverability surface is the composer's own frame, the note line, the README, and this record.
(2) The brief's "UNCHANGED" f9-toggle pins contain `Input` queries — impossible by construction
once item 1 lands; resolved by the owner's own ~1197 precedent, mechanical-only, named at every
site. (3) The `Input.Submitted` handler paths retired WITH the `Input`s (not parked as dead
shims): one gate per door, the same messages. (4) `show_proposal`'s comment claimed
"clicking/tabbing back to the field" — `tab` is the desktop's window cycle (measured this chunk,
the same stale-claim class BM2 chased); corrected in place. (5) `soft_wrap=True` on the composer
(display only) and the new-answer `scroll_home(animate=False)` are the two small judgement
calls, stated here. (6) The owner's prompt carried one figure this record must set straight: a
"five-row button box" at `ai_chat.py:69-71` — the live file has no such thing (69-71 is the class
statement; both button rows are `height: 3`, `ai_chat.py:120` / `ai_region.py:134`); corrected at
ruling time, recorded here as prompt provenance, not a live-file finding.

**Suite arithmetic.** The SUITE OF RECORD stands as **2739 OK (skipped=1)** under
`env -u NO_COLOR -u FORCE_COLOR -u COLORTERM` — unchanged by this chunk's measurement. A fresh
session-env run (this builder shell carries `NO_COLOR=1`) of the same tree came back
`Ran 2739 tests in 6418.893s — FAILED (failures=8, errors=37, skipped=1)`: that is NOT a baseline
and not a suite of record — the COUNT matched the record and every miss is the NO_COLOR
product-side reproduction below (all classes green standalone under `env -u`, plus one roster
LargeFile miss with a standalone pass). AI-2 adds **+25 tests** (12 + 13), renames
1, removes 0 → **certified full-suite total 2764**: `Ran 2764 tests in 5603.089s` /
`OK (skipped=1)`, exit 0, idle+alone inside tmux on the venv interpreter under the `env -u`
trio (wall-clock 14:30:40.218Z → 16:04:06.157Z = 5605.939s), no failure and no flake fired.
**2764 OK (skipped=1) is the suite of record for `7794a2d`.** Targeted runs of the final tree
(session env unless noted): `test_ai` 88 OK, `test_ai_region` 54 OK, `test_ai_inline` 25 OK,
`test_i18n` 41 OK,
`test_menubar` 33 OK, `test_architecture` 66 OK, `test_wm` 105 OK, `test_keymap` 38 OK,
`test_editor` 62 OK, `test_bashrcview` 63 OK, `test_settings_app` OK, `test_registry` 31 OK and
`test_survival` 37 OK under `env -u NO_COLOR -u FORCE_COLOR -u COLORTERM` (their in-session misses
are the NO_COLOR terminal class, both named below). Two E-era in-region tests
(`test_apply_refuses_after_any_change_and_names_the_fix`,
`test_the_editor_keeps_working_while_the_request_runs`) were hardened to §0e's
`threading.Event`-gate method — NAMED retargets, strength kept: the old waits polled the
TRANSIENT busy window and this box measured both rounds landing before the first poll (the same
disease the roster's RegionInlineFlow entry names); the gate makes "while the request runs" a
certain fact instead of a sleep.

**The NO_COLOR terminal-render finding (recorded, unfixed, not this chunk's files).** The
session-env run carried `NO_COLOR=1`; every terminal-window class failed on
`AttributeError: 'NoneType' object has no attribute 'color'` inside Textual 8.2.8 `filter.py:62
monochrome_style` (50 log occurrences), and a direct headless boot of the real `NhsdApp` with
`NO_COLOR=1` + a terminal window reproduces the crash — the terminal surface hands the nocolor
filter a `None` style. Belongs to the terminal lane; named here so a future `NO_COLOR=1` suite
run is read correctly, and so the class is not waved through as "the usual flake". This
advances `~/team/cards/NO_COLOR-render-crash.md` from **needs-repro** to **reproduced**
(2026-12-19): the real `NhsdApp` booted headless with `NO_COLOR=1` and a terminal window raises
the crash on demand. The card's blast-radius step (three window sizes, which surfaces break,
capture evidence) is NOT done here and stays with whoever picks the card up.

---

## 0l. Chunk AI-3 implementation record (2026-12-20): the composer pasted every block twice, and the tall-paste note was CR-blind

**What this chunk is.** Two paste defects in the shared composer, both measured on the live SSH
wire by the owner (`~/team/reports/AI-PASTE-DIAG-report.md`; raw bytes in
`~/team/diag/ai-paste-diag/logs/capture-owner-{putty2,wt}-*.jsonl` — the file named `putty-084950`
is a mislabelled second Windows-Terminal run, its payload is CR; `putty2` is the real PuTTY, LF).
One code file changed: `nhsd/widgets/ai_composer.py`. No geometry, no key, no message contract, no
schema field, no service change. §0k's paste paragraph above carries the correction pointer.

**Defect 1 — one `events.Paste`, two inserts.** The wire was cleared first, at the driver's own fd:
**88 bytes, `ESC[200~` once, the 76-byte payload once, `ESC[201~` once → exactly one
`events.Paste`, zero `events.Key`** (and the synthetic control confirms the same for four different
chunkings, including the closing marker arriving in a later read). The doubling is framework
dispatch: 8.2.8's `MessagePump._get_dispatch_methods` walks the widget's MRO and yields `_on_paste`
from **every** class that defines it in its own `__dict__` — its `methods_dispatched` dedup covers
only the decorated-handler branch — and `_on_message` invokes each yielded handler.
`AiComposer.__mro__` defines `_on_paste` twice (`AiComposer`, `TextArea`), and
`AiComposer._on_paste` also called `await super()._on_paste(event)`, so `TextArea._on_paste` —
which is not idempotent, it inserts at the cursor and moves it — ran **twice**. Measured on both
doors: insert #1 at `[0,0]`, insert #2 at `[5,0]`, buffer 6 → 11 lines, sha
`51012eb39cba19ce → 3cf299e1321a9c4f`.

**The fix, and the rule it follows.** The `super()` call is **removed**; the framework dispatches
the inherited handler. This is the same posture §0k already took for `enter` — "TextArea's own
behaviour, nothing here overrides it" — applied to paste. `AiComposer._on_paste` now posts `Pasted`
and nothing else. No flag, guard or workaround was invented: the framework was confirmed to reach
the base handler on every path exercised (headless real dispatch, live pty, both doors), which was
the condition the brief set for proceeding.

**Defect 2 — the note counted only LF.** `lines = event.text.count("\n") + 1`. The two clients
differ on the wire, measured: **PuTTY sends LF, Windows Terminal sends bare CR.** For the CR shape
the count was 1, so a 6-line paste posted no `Pasted` at all while the document grew to six lines
— the honesty note was silently absent on exactly the CR client. (That also explains why §0k's
"the note appears" never reproduced the owner's "no note" observation: it was a client-shape
difference, not the busy guards.) **The fix normalises `\r\n` and `\r` to `\n` before counting.**
It was chosen over `len(text.splitlines())` because the document's own line arithmetic
(`Document.replace_range`: `splitlines()` plus an appended empty line when the text ends in a
newline) counts a trailing break as an extra line, and `splitlines()` alone under-reads it by one.
Measured after the fix, `Pasted.lines` equals the resulting `document.line_count` for every shape:
LF 6, CR 6, CRLF 6, trailing-LF 7, single 1, empty 1.

**Unchanged, deliberately.** The threshold `lines > COMPOSER_ROWS` (`COMPOSER_ROWS = 2`), the
`Pasted(lines=, chars=)` message shape, and both consumers (`ai_chat.py on_ai_composer_pasted`,
`ai_region.py on_ai_composer_pasted`). Also measured and asserted rather than assumed: the document
normalises CR and CRLF into its own newline, so all three shapes leave the **identical** buffer
(owner captures: sha `874f392bb10b878c` for both the LF and the CR paste) — the new tests assert
that measured buffer.

**The integration fact this chunk measured (and the blind spot it closes).** A test that calls
`await widget._on_paste(event)` **directly** runs exactly ONE handler from the MRO, so it cannot
observe the interaction between two of them. Four §0k paste tests were green across the doubling
for precisely this reason. Paste tests now deliver through `tests.helpers.paste_through_app`, which
posts the event to the App's queue and takes the route a terminal's bytes take: `App.on_event` →
the `events.Paste` branch (`app.py:4142-4146`) → `focused._forward_event` → the widget's pump →
`_dispatch_message` → `on_event` → `_on_message` → the MRO walk. Public API only, and the focus it
relies on is asserted. One related trap is recorded in the helper: a bare
`widget.post_message(Paste)` leaves the event **un-forwarded**, so it bubbles to the App and is
forwarded a second time (measured: 4 inserts) — a test written that way fails for the wrong reason.

**Test retargets (every one NAMED, none deleted, none weakened).** `test_ai.py`:
`test_multiline_paste_lands_intact_and_says_so`, `test_a_paste_that_fits_the_box_is_not_announced`.
`test_ai_region.py`: `test_a_tall_paste_is_named_on_the_status_line`,
`test_composer_edits_never_dirty_the_document` (paste step only). Every assertion stands; only the
delivery moved. The now-unused `from textual import events` in both files was removed with them.

**New pins (+8 tests; §0k's numbers amended here, not rewritten).** On both doors, through real
dispatch, with the owner's verbatim canary: `test_a_pasted_block_lands_exactly_once`,
`test_a_cr_paste_lands_once_and_still_names_itself`, `test_a_crlf_paste_lands_once_and_still_names_itself`,
`test_a_single_line_paste_lands_once_and_stays_silent`. **Proof they bite:** against the unfixed
tree 11 of the 12 paste tests fail on the doubled buffer; with defect 1 fixed alone, exactly one
fails — `AssertionError: '' != 'pasted'` on the CR leg — isolating defect 2; with both, all 12 pass.

**Suite arithmetic.** `test_ai` 88 → **92**, `test_ai_region` 54 → **58** (+8 total);
`test_ai_inline` 25 and `test_architecture` 66 unchanged. Targeted run (`env -u NO_COLOR -u
FORCE_COLOR -u COLORTERM`, inside tmux, venv interpreter, box idle): those four modules →
**`Ran 241 tests in 732.709s` / `OK`**, exit 0. **Predicted full-suite total 2772** (2764 + 8) —
**CONFIRMED**: the certifying full suite ran on the final tree, owner-run idle+alone in tmux
under `env -u NO_COLOR -u FORCE_COLOR -u COLORTERM`: **`Ran 2772 tests in 5382.452s` /
`OK (skipped=1)`**, no flake fired. **2772 OK (skipped=1) is the suite of record for the AI-3
paste fix**; 2764 stays the record for `7794a2d`.

---

## 0m. Chunk IDE-AI-1 implementation record (2026-12-24): the IDE AI panel — plan/build modes, one panel

**What this chunk is.** The IDE gets its own AI surface for the first time: ONE docked panel,
toggled between PLAN (chat) and BUILD (propose→review→accept) modes like OpenCode, opened on `f5`,
flipped on `ctrl+b` / a split button / a palette row. §0c/§0f/§0g/§0k/§0l built the *editor's*
doors (f9 chat, f5 inline, the shared `widgets/ai_*` family); this chunk ports that machinery into
the IDE as **copies, adapted** — the owner ruled copy-don't-import (§2), and the copy is also
forced by this window's own rule that no `Button` survives here (`test_the_shortcuts_control_is_not_
a_button_widget`), so the region's framed Buttons became the IDE's `BarChip`s. `services/ai.py`
grew two additive doors on the SAME transport; `apps/ide/` grew the panel. No new dependency, no
app-to-app import, `apps/ide/` still three files, `f9` still IDE Check.

**The copy-don't-import ruling, and the contradiction it resolves.** The live docs said the
opposite plan: `widgets/ai_region.py:10` ("the future IDE port consumes the SAME class"),
`widgets/ai_chat.py:5-7` ("the IDE is a later consumer of the same class"),
`architecture-and-layout.md:10/:122-124` ("the future IDE port re-uses the same class"), and this
file's §0g ("the IDE port will reuse the REGION"). The owner's brief for this chunk explicitly
ruled copy-don't-import instead, "exactly like the search helpers already copied into
ide/editing.py". The owner's ruling wins (the coordinator's/owner's later ruling is the current
authority over the earlier plan — `architecture/README.md`'s own precedence), and the technical
reason is independent of §2: the shared widgets use Textual `Button`, which this window forbids,
so the surface had to be rewritten for the IDE regardless. The stale "re-uses the same class"
claims are corrected in the `architecture/README.md` Later-rulings map, not by editing the mirror.
(Note: importing `nhsd.widgets.ai_*` would NOT have violated §2 — widgets is not an app; the copy
is the owner's design choice, implemented as ruled.)

**What shipped** (each consumer named the day it lands — §6's rule holds):

* `nhsd/settings.py` — two additive `AiSettings` fields, `ide_plan_instruction` and
  `ide_build_instruction`, each with a shipped default (`AI_IDE_PLAN_INSTRUCTION_DEFAULT`,
  `AI_IDE_BUILD_INSTRUCTION_DEFAULT`) and the same printable/bounded/non-empty shape rule as
  `ai.inline_instruction`, expressed through a new shared `_ai_prompt_field` helper so a third
  prompt field costs one call and `_ai_inline_instruction`'s pinned warning strings are untouched.
  `ai.inline_instruction` is NOT repurposed — the editor keeps it. The section's docstring already
  stated the additive rule; this is that rule applied.
* `nhsd/services/ai.py` — `plan_chat(question, context)` and `build_edit(instruction, transcript)`,
  both on the SAME `_chat_payload`/`_request`/`_call`/`_reply_from` doors (still one transport, no
  second HTTP path), each carrying a system message (the live `ai.ide_*_instruction` or its floor
  `IDE_PLAN_INSTRUCTION_FLOOR`/`IDE_BUILD_INSTRUCTION_FLOOR`, the `INLINE_INSTRUCTION_FLOOR`
  pattern). `plan_chat` is a conversation: the chat 300 s ceiling, the file framed READ-ONLY as
  data (`IDE_PLAN_FRAMING`). `build_edit` is a code ask: the inline 60 s ceiling, the plan
  transcript fenced as data beside the instruction (`IDE_BUILD_FRAMING`); its answer is proposed
  code the caller extracts (`extract_replacement`) and reviews — the method returns text, never an
  edit. Two pure helpers: `plan_file_context(lines, cursor_row, context_lines, cap)` (the whole
  file when it fits, else a bounded excerpt around the cursor, with a `truncated` flag) and
  `plan_transcript_context(transcript, cap)` (the recent end survives a cut). Both keep the
  `enabled=False` / no-model / empty / `MAX_PROMPT_CHARS` refusals **before the wire**, so
  `enabled=False` blocks all network on both IDE doors (proven by a recording opener).
* `nhsd/apps/settings/categories.py` + `apps/settings/view.py` — a new **IDE panel** group with the
  two rows, both LIVE (read per ask by the IDE view against the live section), same str/PromptScreen
  treatment as `ai.inline_instruction` (see the deviation note on "multiline editors"). The AI
  placeholder no longer lists the IDE as deferred — it states where each door lives.
* `tools/wizard.py` — the schema mirror grew in lockstep (the AI-1 owner ruling applied again):
  the two fields join the `ai` page as plain `str` knobs (not `choice`, not `EXCLUDED`); counts
  move 63→65 fields, 58→60 offered knobs.
* `nhsd/apps/ide/editing.py` — the copied `IdeAiComposer` (`AiComposer` adapted: `ctrl+g` send,
  `ctrl+l` scroll, the AI-3 paste fix carried whole — `_on_paste` posts `Pasted` and NOTHING else,
  never `super()`, so one paste lands once), the pure diff renderer `ide_diff_text`/`_safe_line`
  (from `ai_region.py`, tabs kept, tail counted), `edit_end_location` (the Phase F caret rule), and
  the mode constants. `SEND_KEY`/`SCROLL_KEY`/`COMPOSER_ROWS` are copied as literals and pinned
  equal to `widgets/ai_composer.py` by `tests/test_ide_ai.py` so the two doors cannot drift.
* `nhsd/apps/ide/view.py` — `IdeAiPanel`, the ONE docked panel (right of the body, `display`-hidden
  until `f5`, steals columns never rows, declines below its floor with a note that names the fix).
  Its header is a split button: a `Static` label in WORDS (`[ Plan Mode ]` / `[ Build Mode ]`, the
  non-colour current-state signal) beside a `BarChip` glyph half (`[~]` / `[+]`) that is the only
  clickable part. One composer at the bottom; its `ctrl+g` posts `PlanSent` in plan mode and
  `BuildSent` in build mode. The build body carries the diff and `Accept`/`Reject` `BarChip`s plus
  `a`/`r`/`esc` priority bindings (the region's mechanism — live only while the diff holds the
  keyboard, inert without a proposal). `IdeAiTranscriptScroll` carries the answer-scroll parity and
  the `q`-shield on the transcript only (never the diff, so `a`/`r` stay live). The view owns the
  workers (`ide-ai-plan`, `ide-ai-build`, exact-group cancel), the plan transcript, the build
  proposal, the drift pin and the edit.

**The apply contract, copied and adapted (docs §0f/§0h).** At BUILD send time the view captures
`cursor = area.cursor_location`, `pane_id`, and `revision_pin(pane_id, area.text, cursor, cursor)`
into a frozen `_BuildEntry`; the default injection target is INSERT AT CURSOR, so the range is the
empty range at the cursor (`start == end == cursor`). Accept re-checks the pin against the LIVE
document and refuses on ANY drift — a keystroke, a save, or a buffer switch (the pane id is the
buffer identity, and `on_tabbed_content_tab_activated` bumps a token that drops an in-flight answer
and clears a shown proposal, so switching tabs between proposal and accept refuses, never writes
into the new buffer). Unchanged, it runs `area.history.checkpoint()` + ONE
`area.replace(replacement, start, end, maintain_selection_offset=False)` — one `Edit` = one
`history.record` = one `ctrl+z` reverses the whole insert (verified at the venv source, §0f) — then
lands the caret at `edit_end_location(start, replacement)` (the end of what was applied) and hands
the keyboard back through the one shared `_hand_back_keyboard` (the Phase F close-focus rule).
Reject/cancel write nothing and restore the capture caret.

**Plan mode cannot write — structural, not a hope.** The panel exposes no Insert/Accept in plan
mode at all; the only path to a buffer edit is `AcceptRequested`, which the panel can raise only in
build mode with a proposal shown, and `_apply_build_proposal` checks the mode again. A test proves
that in plan mode a question and its answer leave the buffer byte-identical and that calling the
accept door directly in plan mode refuses and writes nothing.

**The bounds, restated for the new doors (no new number invented).** Every bound §0c/§0f chose is a
property of the request, not of the door:

| door | bound | value | why |
|---|---|---|---|
| `plan_chat` | `REQUEST_TIMEOUT_SECONDS` | 300.0 s | a conversation about a file; §0c's measured cold-load facts apply unchanged |
| `build_edit` | `INLINE_REQUEST_TIMEOUT_SECONDS` | 60.0 s | a code ask watched at the cursor, the inline door's own ceiling (§0f) |
| both bodies | `MAX_PROMPT_CHARS` | 8 192 | the framed prompt is refused before the wire; the plan context and the build transcript are pre-bounded to 4000 (`IDE_PLAN_CONTEXT_CHARS`/`IDE_BUILD_TRANSCRIPT_CHARS`, the `MAX_INLINE_CONTEXT_CHARS` figure) so the framing keeps headroom |
| both replies | `MAX_RESPONSE_CHARS` / `MAX_RESPONSE_BYTES` | 16 384 / 128 Ki | unchanged (same `_reply_from`) |
| both prompts | `ai.ide_*_instruction` | ≤ 4000, printable, non-empty | the `_ai_inline_instruction` shape rule, floors in `services/ai.py` |

**The keys, verified before binding (the §0k inventory method).** `f5` is bound nowhere in `nhsd`
except the editor's inline door; `TextArea`'s f5 `select_word` is commented out (8.2.8
`_text_area.py`); the IDE's own table skipped f5; the byte `ESC[15~` decodes to `f5` (the §0f pty
proof). `ctrl+b` was freed at desktop level by C2 R3 and is bound by nothing in `nhsd` or
`TextArea`; `0x02` is not a Linux termios `c_cc` special (checked against the default table — the
§0k "check `tcgetattr` too" rule; no live pty was available in this session, recorded as a limit).
Both are non-priority on `IdeView`, so they bubble from the focused text area/composer like
f2/f8/f9/f10. `f9` is UNTOUCHED (still Check) and the composer/panel never bind it, so Check still
fires with the panel open and the composer focused (pinned). The palette rows are registered the
ruling B way — as `palette_actions()` duck rows run through the one `shell/actions.run` executor.

**Floor (derived, pinned).** `IDE_PANEL_COLS = 30` (the controls it must show whole are `BarChip`s,
not 16-column Buttons); `IDE_AI_MIN_COLS = 30 + 26 (tree) + 14 (editor floor) = 70`;
`IDE_AI_MIN_ROWS = 11`. The default IDE window (76×22 → content 74×19) clears both, so the panel
opens on first use; a 40-column tile (content 38) declines with "widen", and the layout never moves.
**AI-4 amendment (2026-12-30):** the first constant is now `IDE_PANEL_MIN_COLS` — the same 30, and
the same 70 — because the panel wears `width: 35%` with `min-width: 30`: 30 is the FLOOR, not the
width. §0n.

**Deviations from the brief, and why.** (1) **copy-don't-import vs the docs' "re-uses the same
class"** — resolved by the owner's explicit ruling (above); recorded in the Later-rulings map.
(2) **"multiline editors, same treatment as the existing inline_instruction row"** — the live
`ai.inline_instruction` row is NOT a multiline editor: it is a `str` row edited through the
existing single-line `PromptScreen` (`apps/settings/view.py::edit`). The concrete anchor in the
brief ("same treatment as the existing inline_instruction row") is unambiguous, so the two new rows
take exactly that treatment; building a new multiline settings widget would be inventing a control
that does not exist for `inline_instruction` today. Flagged, not invented around. (3) **panel dock
side and width** — the brief specified "one panel" but not its geometry; the IDE's 26-cell tree
makes the editor's 40-column dock not fit at the default window, so the panel is a 30-column
right-dock sized by its `BarChip` controls, with the derived floor above. (AI-4: 30 is that dock's
**floor** now, and 40 is `REGION_MIN_COLS` — the widths themselves are 35 % of the window. §0n.) (4) **`build_edit` sends
the plan transcript as context, not the file** — the brief named the transcript as build's
travelling context and the file as PLAN's read-only context; build does not re-send the file (the
transcript is the file's discussion). (5) **plan/build timeouts** — the brief said respect the
existing bounds; plan is a conversation (chat 300 s) and build is a code ask (inline 60 s), reusing
existing numbers rather than inventing new ones.

**What IDE-AI-1 does NOT do, plainly.** No streaming, no conversation persistence (the transcript
is in-memory, derived, never written to disk or session), no context-window/token management, no
agent behaviour, no tool calling, no re-anchoring of a drifted proposal (re-invoke only), no
per-buffer build queue (one proposal per window, latest wins), no IDE wiring of the editor's f9
chat shape (f9 stays Check), no new dependency, no new session field, no new signal, no new app.
The editor's f5/f9 region and its `services/ai.py` doors are untouched.

**Tests.** `tests/test_ide_ai.py` (35): the copied composer's chords/box pinned equal to the shared
widget; the panel floors derived; the mode label/glyph; `edit_end_location` and the tab-surviving
diff; `plan_chat`/`build_edit` bounds, floors, system prompts on the wire, and the pre-wire
refusals; `plan_file_context`/`plan_transcript_context` honesty; the two config keys validate/floor/
round-trip with every existing `ai.*` key untouched; and the desktop class — f5 open/close with the
label correct on first open (default PLAN), f5 bubbling from the focused composer, ctrl+b / the
split button's right half / the palette row all flipping the mode, plan mode reaching no write,
build apply as one undo with the caret at the end, the drift pin refusing after a user edit AND
after a buffer switch, the copied composer pasting once on LF/CR/CRLF through real dispatch,
`enabled=False` touching zero network on both modes, f9 still firing Check with the panel open and
the composer focused, and the sub-floor decline with an unmoved layout. Retargets (every one NAMED,
none deleted, none weakened): `tests/test_actions.py` (the IDE golden grows `PRE_IDE_AI1 → EXPECTED`
by exactly f5+ctrl+b, with a new `GoldenEvolutionIdeAi1Test` and f9-still-Check pinned),
`tests/test_settings_app.py` (the AI refs tuple eight→ten rows, the four-group heading, the LIVE
tags, the narrow-pane ten-row pin, the desktop keys list), `tests/test_wizard.py` (63→65 fields,
58→60 knobs, the "60 offered" message), and `tests/test_ide.py` (the BarChip count grows by the
panel's three chips; the no-`Button` promise still asserted).

## 0n. Chunk AI-4 implementation record (2026-12-30): the dock grows with the window, and the blurred frame stops going black

**What the owner reported, and what was actually wrong.** Two claims, both reproduced headlessly
on this tree before anything was edited (`~/team/probes/panel_probe{6,12,13,14}.py`, re-run here
for the before-tables). (A) the AI dock never grows with the window — true, and by design:
`AiRegion` was `width: 40` (`ai_region.py:122`, `REGION_COLS = 40` at `:63`) and `IdeAiPanel` was
`width: 30` (`apps/ide/view.py:576`, `IDE_PANEL_COLS = 30` at `:147`), while the body beside them
is `width: 1fr` and absorbs every extra column. (B) "when I click away, the text and borders turn
black" — **not a focus bug**: it is `$border-blurred`, the colour every unfocused `TextArea`/scroll
frame resolves to. The dock's *body text* never changed; what went to colour 0 was the frame and
the `border_title`/`border_subtitle` words riding it.

### Defect A — proportional width, floor preserved

Measured before (this builder's own probe, `.region` widths; "window cols" is the OUTER window,
view content = cols − `CHROME_COLS` 2):

| window cols | content | editor dock | text area | dock % |
|---|---|---|---|---|
| 72 | 70 | — | 70 | dock refused (content < 72) |
| 80 | 78 | 40 | 38 | 50.0 |
| 100 | 98 | 40 | 58 | 40.0 |
| 120 | 118 | 40 | 78 | 33.3 |
| 160 | 158 | 40 | 118 | 25.0 |
| 200 | 198 | 40 | 158 | 20.0 |
| 240 | 238 | 40 | 198 | 16.7 |

| window cols | content | IDE panel | editor column | panel % |
|---|---|---|---|---|
| 70 | 68 | — | 40 | panel declined (content < 70) |
| 80 | 78 | 30 | 20 | 37.5 |
| 120 | 118 | 30 | 60 | 25.0 |
| 160 | 158 | 30 | 100 | 18.8 |
| 200 | 198 | 30 | 140 | 15.0 |
| 240 | 238 | 30 | 180 | 12.5 |

After, same instrument:

| window cols | content | editor dock | text area | dock % |
|---|---|---|---|---|
| 74 | 72 | **40** (floor) | 32 | 54.1 |
| 80 | 78 | 40 (floor) | 38 | 50.0 |
| 100 | 98 | 40 (floor) | 58 | 40.0 |
| 112 | 110 | 40 (floor) | 70 | 35.7 |
| 120 | 118 | **41** | 77 | 34.2 |
| 152 | 150 | **52** | 98 | 34.2 |
| 160 | 158 | **55** | 103 | 34.4 |
| 192 | 190 | **66** | 132 | 34.4 |
| 200 | 198 | **69** | 129 | 34.5 |
| 240 | 238 | **83** | 155 | 34.6 |

| window cols | content | IDE panel | editor column | panel % |
|---|---|---|---|---|
| 72 | 70 | **30** (floor) | 14 | 41.7 |
| 100 | 98 | **34** | 36 | 34.0 |
| 120 | 118 | **41** | 49 | 34.2 |
| 160 | 158 | **55** | 75 | 34.4 |
| 200 | 198 | **69** | 101 | 34.5 |
| 240 | 238 | **83** | 127 | 34.6 |

The rule: `width: 35%` + `min-width: <floor>`, and **no** `max-width` (the owner asked for "the
bigger the window, the bigger the right panel" and did not ask for a cap). Where 35 % computes
narrower than the floor, **the min wins** — measured: every window at ≤114 content columns for the
editor and ≤85 for the IDE. The `width: 1fr` siblings are untouched; that is what makes the left
grow as well.

**The rounding, stated honestly.** The brief wrote `round(0.35 * content)`. Textual resolves a
percentage to an exact `Fraction` (`css/scalar.py::_resolve_width`) and the layout truncates it
with `int()` (`layouts/grid.py:346`), so the product is `35 * content // 100`. Swept across content
102…124 on this tree the two formulas disagree at 116, 117, 119 and 122, and the measured dock
matched the **truncation** at all four. The tests pin the measured arithmetic and say why.

**The rename.** `REGION_COLS` → `REGION_MIN_COLS`, `IDE_PANEL_COLS` → `IDE_PANEL_MIN_COLS`: the
spelling said "width" while the number had become a floor. No compatibility alias was kept — a
second name for one figure is exactly the drift the pins exist to catch. Sites (post-change lines):
`ai_region.py:70` and `__all__` at `:457`, `apps/editor/view.py:177/:293`,
`apps/ide/view.py:152/:158/:2893`, `tests/test_ai_region.py` (import + both floor pins),
`tests/test_menubar.py:181/:186/:322`, `tests/test_registry.py:167`,
`tests/test_ide_ai.py:58/:137`. `AI_REGION_MIN_COLS` stays **72** and
`IDE_AI_MIN_COLS` stays **70**; every existing floor pin passes with the same numbers.

**The follow-on that made this a fix rather than a regression in disguise.** Two literals were
derived from a 40-wide dock and kept clipping once the dock was 55–83 columns wide:

* `ai_region.py:258` `fit(strip_control(text), 38)` — 38 was "40 minus `padding: 0 1`". Now
  `AiRegion._line_cols()` reads the widget's own `content_region.width` (guarded `> 0`; before the
  first layout the floor's 38 is the honest answer), the folded text is stored (`_status_line`,
  `_head_line`) and `on_resize` re-paints, so the clip follows the box rather than freezing the cut
  made when the dock was narrow. Measured: a 69-column dock paints a 67-cell status line where the
  old code painted 38.
* `show_proposal`'s head line, whose comment claimed "38 usable columns": same rule, same helper.
  The caption is still short ON PURPOSE (a clipped caption is the defect this region exists to
  prevent); what changed is that the clip is the box's width. §9's discipline is unchanged:
  **one line, folded, clipped — never wrapped, never grown.**
* `AI_PANEL_MIN_COLS` (`ai_chat.py:68`) was exported and read by NOTHING (measured: only the
  definition and `__all__`), and it claimed 48 columns where the panel's own box at the dock floor
  is **38**. Ruled **option (a)**: retarget the constant to the measured figure and pin it —
  `AI_PANEL_MIN_COLS = 38`, pinned equal to `REGION_MIN_COLS - 2` and to the live
  `panel.region.width` by
  `RegionWidthTest.test_the_chat_panel_floor_is_the_dock_floor_it_lives_in`. Option (b) — enforcing
  it as the panel's own width door — would have added a second decline path the owner did not ask
  for, so it was refused.

**Height is out of scope, as ruled.** `REGION_INLINE_MIN_ROWS`, the button row's three rows, the
bindings and both floors' arithmetic did not move.

### Defect B — `$border-blurred`, both tiers

Measured, cell-by-cell on the same cells, keyboard moved from the composer to the document:

| tier | frame | before (focused → blurred) | after (focused → blurred) |
|---|---|---|---|
| 8-colour (`TERM=xterm`) | `AiComposer` border + title + subtitle | `a5` → **`a0`** (black) | `a5` → **`a8`** (grey) |
| 8-colour | `#ai-answer` border | `a5` → **`a0`** | `a5` → **`a8`** |
| 8-colour | `IdeAiComposer` border + title | `a5` → **`a0`** | `a5` → **`a8`** |
| 8-colour | `#ide-ai-transcript` border | `a5` → **`a0`** | `a5` → **`a8`** |
| truecolour | `AiComposer` border + title | `#0178d4` → **`#191919`** | `#0178d4` → **`#5a5a5a`** |
| truecolour | `#ai-answer` border | `#0178d4` → **`#191919`** | `#0178d4` → **`#5a5a5a`** |
| truecolour | `IdeAiComposer` border | `#0178d4` → **`#191919`** | `#0178d4` → **`#5a5a5a`** |
| both | `AiChatPanel` / `IdeAiPanel` identity frame (`border: round $primary`) | `a4` / `#0178d4` — never changed | unchanged |
| both | `#region-inline-head`, `#region-status`, `#region-diff`, the typed text | `df` / `e0e0e0` — never changed | unchanged |

`#191919` on a `#1e1e1e` ground is a 4-level delta: not literally black, and functionally
invisible. Same diagnosis, same fix.

**Why it was black.** Two paths, both ending unreadable. The ANSI downgrade table hardcoded it —
`nhsd/services/theme.py:96` `ANSI_VARIABLES_DARK["border-blurred"] = "ansi_black"` and `:111`
`ANSI_VARIABLES_LIGHT = "ansi_white"`, the invisible end of the palette on each ground. Above 256
colours the variable is not set at all, so Textual derives it — `design.py:416`
`colors["border-blurred"] = surface.darken(0.025)`.

**The fix is theme-layer, not widget-layer.** The house guard
`test_the_region_and_panel_css_use_only_theme_tokens` (regex `_HARDCODED_COLOUR`) forbids a hex in
widget CSS and still passes: **no widget CSS colour changed**. Both legal seams were used, and the
tiers are separated honestly:

1. **The 8-colour floor.** `ANSI_VARIABLES_DARK`/`_LIGHT` now say **`ansi_bright_black`** (colour 8
   — the one ANSI slot that reads as grey on both grounds, distinct from the `ansi_magenta`/
   `ansi_blue` that carry the focused frame). The tables stay the **floor** for a theme that says
   nothing, so a third-party file cannot resurrect the black frame by silence.
2. **The full-colour tiers.** Each of the five built-ins gained a `variables` block setting
   `border-blurred` in its own palette's direction: `nhsd-night` `#5a5a5a` (surface `#1e1e1e`),
   `monokai` `#6a6a5f` (`#2E2F30`), `solarized-dark` `#586e75` = base01 (`#073642`), `nhsd-day`
   `#a8a8a8` (`#E4E4E4`), `solarized-light` `#93a1a1` = base1 (`#EEE8D5`). The test asserts the
   **contrast** (≥ 0.15 of Textual's perceptual brightness from that theme's own `surface`, and
   ≠ `border`/`primary`), not these hexes.
3. **The schema amendment the brief predicted.** A file's `variables` merge over the whole ANSI
   dict, so a hex from (2) would be handed to an 8-colour terminal — a tier lie. `ThemeDefinition`
   grew an **`ansi_variables`** map, parsed like `variables` (`_ansi_variable_map`, mirroring
   `_role_map`'s "malformed → warn, drop that one entry, never fatal" posture and its `_note`-key
   tolerance) and merged **last, on the ANSI branch only**; `variables` stays the colour branch's.
   A value must be an ANSI colour name (bare or `ansi_`-prefixed, normalised to Textual's spelling)
   or one of the new `ANSI_STYLE_KEYWORDS` (`none`, `reverse`, … — the floor tables themselves carry
   those, so refusing them would make the seam unusable for half its variables). A hex, a non-string
   or an unknown name costs one warning and that entry, never the theme. Every built-in states
   `ansi_variables.border-blurred = ansi_bright_black` explicitly, so the intent is in the data.
4. **`COLOR_ROLES` did not grow.** `border-blurred` is a *variable*: that tuple feeds `Theme(...)`
   constructor kwargs and Textual has no `border` field, so adding a role breaks `theme_for`.
5. **§14.** The focus state stays legible on 8 colours without relying on hue: the frame paints or
   it does not, the `border_title`/`border_subtitle` words still paint on it, and the
   `:focus → $border` rule (`ai_chat.py:183`, `apps/ide/view.py:610`) is untouched and now
   positively tested (`test_the_chat_answer_frame_blurs_and_focuses_too`). Nothing was removed, and
   blurred ≠ focused in every theme, so the colour change survives as an *additional* cue.

**Refused, with the reason.** The dim/dark text styles and every `$text-muted`/`dim` Static line
(`#region-status`, `#ai-note`, `#ide-ai-note`) were left alone: measured, they do **not** change on
blur (the probe's `head`/`status` rows are byte-identical focused vs blurred) and the owner did not
report them. No component of the owner's complaint is unattributed to `$border-blurred`, so no
scope was widened. Height, the button-row rule, the bindings, both floors' arithmetic, `max-width`,
widget CSS colour literals, and the frozen records `00`–`23` are all out of scope as ruled.

**Test retargets (every one NAMED, none deleted, none weakened).**
`tests/test_ai_region.py`: the import, the two floor pins (`REGION_COLS` → `REGION_MIN_COLS`, same
40 and same 72) and the file's acceptance-list docstring; `RegionCaseBase` grew a `_make_app()`
door and a `color_system` class attribute (default `""` = the environment's own detection) so every
pre-AI-4 test builds exactly the app it built before; `RegionLabelsTest` grew `size = (240, 30)`
and a fifth SWEEP rung at 200 columns (every existing rung kept verbatim — they are explicit window
sizes and the WM clamps, so a bigger area can only show more).
`tests/test_menubar.py`: the geometry import, the `+32` pin, and
`test_the_sheet_is_wide_enough_by_construction`'s docstring ("Fixed width" → "Width floor", since
the sentence it rests on is now half-true). `tests/test_registry.py`: one docstring mention.
`tests/test_ide_ai.py`: the import and the `IDE_AI_MIN_COLS == IDE_PANEL_MIN_COLS + 26 + 14` pin
(same 70); the desktop harness split into `IdeAiCaseBase` + `IdeAiDesktopTest` so the width legs
can reuse the setup **without inheriting the mode tests** — no assertion moved, and
`IdeAiDesktopTest` keeps its own `size = (110, 30)`. `tests/test_theme.py`:
`test_both_terminals_produce_a_complete_registered_theme` extended, not replaced.

**New pins (+29 tests).** `tests/test_ai_region.py` 58 → **72** (+14): `RegionWidthTest` (7),
`RegionBlurredFrameStandardTest` (4) and `RegionBlurredFrameTruecolorTest` (3).
`tests/test_theme.py` 29 → **40** (+11): `BorderBlurredTest` (4), `AnsiVariablesFileTest` (6),
`DowngradeTest.test_a_theme_without_ansi_variables_still_builds_a_complete_ansi_theme` (1).
`tests/test_ide_ai.py` 35 → **39** (+4): the CSS↔constant pin (1) and `IdeAiPanelWidthTest` (3 —
growth measured from `.region`, which asserts the 68-column decline on the way in; floor-held with
the row arithmetic; and the blurred-transcript paint leg).

**Suite.** Baseline **2913 OK (skipped=1)** at `4cce158` → **2942** collected on this tree
(`test_ai_region` 58 → **72**, `test_theme` 29 → **40**, `test_ide_ai` 35 → **39**): **+29, exactly
the prediction**, no test deleted, skipped or weakened. The certifying roster run (idle box, alone,
inside tmux, `env -u NO_COLOR -u FORCE_COLOR -u COLORTERM`, venv interpreter, 11:50:23 → 13:14:41
UTC) came back **`Ran 2942 tests in 5059.374s` / `FAILED (failures=2, skipped=1)`**. Both failures
are `tests/test_editor.py` wall-clock gates — 661 ms and 540 ms against Textual's own 500 ms
`SLOW_THRESHOLD` on the 5 MB feed/replace paths, which touch no dock, no width constant and no theme
variable — and **both pass standalone** (`Ran 2 tests in 27.868s` / `OK`), as they did inside a
targeted `tests.test_editor` run (`Ran 422 tests in 1116.348s` / `OK` across seven modules). This is
the roster flake class §0k already records ("one roster LargeFile miss with a standalone pass").
Both results are quoted verbatim, with the commands, in `~/team/reports/AI-4.md` §4 and §6d; no
threshold was moved to make either one pass.

**Amendment (2026-12-31, BM4) — §0n's renderer discipline has a second consumer, outside the AI
surfaces.** The BashRC Manager's new pending-changes pane (`apps/bashrc/view.py::_diff_body`) is
built on the four rules this section established for the in-region diff: no markup string anywhere
near file content, control-strip per line with **TAB preserved** (`_diff_line` mirrors `_safe_line`
for exactly the reason §0g recorded — indentation on screen must match the indentation that will be
applied), a row cap whose tail is counted and named rather than dropped, and the AI-4 clip rule: a
line is cut to the widget's own box, never to a hard-coded column count, and a resize re-cuts it.
Nothing was imported (`AiRegion._diff_body` is a method of a specific dock, and `apps/bashrc/` sits
at §2's three-file cap), so this is a pattern carried across, and the record of it is the
`architecture/README.md` Later-rulings row plus the 2026-12-31 development-notes entry. Three facts
the AI case never needed, learned here: **prose wraps and diff lines do not** (a wrapped diff row
would misrepresent one file line as two), a line inside a `VerticalScroll` must reserve the
scrollbar's columns **before the bar exists** (measured on 8.2.8: `scrollbar_size_vertical` is 2,
and a child laid out while its content still fits reports the full width — clipping to that paints
a line the box then cuts without a marker), and the pre-layout fallback for a clip is the column's
own CSS `min-width`, pinned equal to the constant (`CHANGES_MIN_COLS`). `widgets/ai_region.py` was
not modified; no colour literal entered either stylesheet, so the `_HARDCODED_COLOUR` guard still
passes for both files.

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
