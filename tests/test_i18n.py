"""§11 P21 — the gettext plumbing: identity, catalogues, XDG resolution, dynamic-data safety.

The phase's own words (§13, P21 gate 1-2): the identity gate is the primary test — with no
catalogue installed every marked string behaves exactly as it did before it was marked — and a
test-built `.mo` proves the end-to-end path for a marked help string and a settings label.
Everything else here is the supporting honesty: missing/corrupt catalogues degrade to identity,
resolution follows the documented locale + XDG rules, and dynamic data is only ever *inserted*
into a translated template, never used as a lookup key.

Two execution shapes, both deliberate:

* **in-process** tests call `nhsd.util.i18n` directly after `reset_domain()` with a patched
  environment — call-time lookups (`_()`, `ngettext()`, `locale_dirs()`) re-resolve, which is
  what a running widget's method-body marks do on every repaint;
* one **fresh-interpreter** test sets the environment *before* Python starts and renders the
  real Help window headless — because marks bound at import/class-definition time (every
  `Binding` description, the `shell/actions.py` help table, `SettingsView.NOTE`/`LIVE`) resolve
  once, at startup,
  against the launched process's environment, which is exactly how a real translated desktop
  comes up. `architecture/21` records the freeze.

`.mo` fixtures are built by hand with stdlib `struct` (no new build dependency); every temp
locale tree lives under a throwaway directory with `HOME`/`XDG_DATA_HOME`/`XDG_DATA_DIRS`
pointed at it, so the host's real locale environment and installed catalogues can never leak
into a result (and never need root).
"""

from __future__ import annotations

import gettext
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from rich.markup import escape

from nhsd.util import i18n

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOMAIN = i18n.DOMAIN

# The fixture vocabulary — one singular line that the key-help surface marks, one settings tag,
# and one plural pair. `fr` is a made-up dictionary here, not a shipped translation (§13: no
# translations ship; this is test data and nothing else).
FR_QUIT = "quitter nhsd"
FR_LIVE = "en direct"
FR_SETTINGS = "Reglages"  # ascii-only so fixture asserts survive any encoding surprise
# The key-help body now *derives* its `q` line (2026-12-01): the msgid is the app binding's own
# `_("Quit nhsd")` from `nhsd/app.py`, not a hand-typed help string. The fixture tracks that —
# the invariant under test is "the marked string in the real rendered body resolves through the
# catalogue", and the rendered body is what changed owner, not what changed shape.
MARKED_QUIT = "Quit nhsd"
HOSTILE = "/tmp/[b]weird %s {name} dir"  # markup chars, a %-style and a {}-style token


def mo_bytes(
    entries: dict[str, str],
    plurals: dict[tuple[str, str], tuple[str, str]] | None = None,
    *,
    plural_rule: str = "nplurals=2; plural=(n != 1);",
) -> bytes:
    """Compile {msgid: msgstr} pairs into the `.mo` wire format (stdlib `struct` only).

    The layout is the documented GNU one — magic + version + counts, an offset table per side,
    then the string data — and `gettext.GNUTranslations._parse` is the contract this matches
    (it reads `(length, offset)` pairs; a `\\x00` in a msgid marks the plural form). The header
    entry carries the charset (Python's parser defaults to ascii without it) and the plural rule.
    """
    items: list[tuple[bytes, bytes]] = [
        (b"", f"Content-Type: text/plain; charset=UTF-8\nPlural-Forms: {plural_rule}\n".encode())
    ]
    for msgid, msgstr in entries.items():
        items.append((msgid.encode("utf-8"), msgstr.encode("utf-8")))
    for (singular, plural), (translated_singular, translated_plural) in (plurals or {}).items():
        key = f"{singular}\x00{plural}".encode("utf-8")
        value = f"{translated_singular}\x00{translated_plural}".encode("utf-8")
        items.append((key, value))
    items.sort(key=lambda pair: pair[0])
    count = len(items)
    table_size = 28 + 16 * count  # header (7 words) + two (length, offset) rows per entry
    keys: list[bytes] = []
    values: list[bytes] = []
    blob = b""
    offset = table_size
    for msgid, _value in items:
        # GNU .mo strings are NUL-terminated: `_parse` requires the slice *end* to sit strictly
        # inside the file (`mend < buflen`), so the terminator lives in the blob, outside `len`.
        keys.append(struct.pack("<II", len(msgid), offset))
        blob += msgid + b"\x00"
        offset += len(msgid) + 1
    for _msgid, value in items:
        values.append(struct.pack("<II", len(value), offset))
        blob += value + b"\x00"
        offset += len(value) + 1
    header = struct.pack(
        "<7I", gettext.GNUTranslations.LE_MAGIC, 0, count, 28, 28 + 8 * count, 0, table_size
    )
    return header + b"".join(keys) + b"".join(values) + blob


def mo_dir(root: Path, language: str) -> Path:
    """The gettext-standard slot for one language under a locale root: `<root>/<lang>/LC_MESSAGES`."""
    target = root / language / "LC_MESSAGES"
    target.mkdir(parents=True, exist_ok=True)
    return target


class CatalogueTestCase(unittest.IsolatedAsyncioTestCase):
    """Base: a throwaway XDG data layout, the documented env chain under our control, clean domain.

    `IsolatedAsyncioTestCase` so the same base serves the synchronous lookup tests and the
    headless-render tests (§0: `unittest` is the runner; Textual's harness is an async context).
    """

    def setUp(self) -> None:
        super().setUp()
        self._tmp = Path(tempfile.mkdtemp(prefix="nhsd-i18n-"))
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.user_locale = self._tmp / "user-data" / "locale"
        self.sys1_locale = self._tmp / "sys1" / "locale"
        self.sys2_locale = self._tmp / "sys2" / "locale"
        for directory in (self.user_locale, self.sys1_locale, self.sys2_locale):
            directory.mkdir(parents=True, exist_ok=True)
        env = {
            "HOME": str(self._tmp / "home"),
            "XDG_DATA_HOME": str(self._tmp / "user-data"),
            "XDG_DATA_DIRS": f"{self._tmp / 'sys1'}:{self._tmp / 'sys2'}",
        }
        patcher = mock.patch.dict(os.environ, env, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.language()
        self.addCleanup(i18n.reset_domain)  # never carry a test's domain into the rest of the suite

    def language(self, *values: str) -> None:
        """Clear the whole documented chain, then (optionally) set `LANGUAGE`."""
        for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
            os.environ.pop(name, None)
        if values:
            os.environ["LANGUAGE"] = ":".join(values)

    def install(self, root: Path, language: str, data: bytes, name: str = DOMAIN) -> Path:
        target = mo_dir(root, language) / f"{name}.mo"
        target.write_bytes(data)
        return target


class IdentityGateTest(CatalogueTestCase):
    """Gate 1: no catalogues installed ⇒ identical behaviour, for both lookup forms."""

    def test_helper_import_loads_no_catalogue_and_never_reaches_for_locale(self):
        """The lazy-init contract, in a fresh interpreter: importing the helper is not using it."""
        probe = textwrap.dedent(
            """
            import os, sys, gettext
            for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
                os.environ.pop(name, None)
            sys.path.insert(0, {root!r})
            import nhsd.util.i18n as i18n
            assert i18n._domain is None, "import resolved the domain eagerly"
            assert i18n._("Settings") == "Settings"
            assert type(i18n._domain) is gettext.NullTranslations, type(i18n._domain)
            assert "locale" not in sys.modules, "the identity fast path reached for the locale module"
            print("LAZY_OK")
            """
        ).format(root=str(PROJECT_ROOT))
        result = subprocess.run(
            [sys.executable, "-c", probe], cwd=str(PROJECT_ROOT), capture_output=True, text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("LAZY_OK", result.stdout)

    def test_import_cost_is_two_small_stdlib_modules(self):
        """§8 shallow-import budget, in the shape a test can assert without a stopwatch.

        The startup numbers live in the delivered note (`python -X importtime`); what pins
        here is the claim behind them: the helper plus its first lookup pulls in neither the
        UI framework nor the locale machinery — the whole addition to the import graph is
        `gettext`/`struct` and what `nhsd/__init__` already carried.
        """
        probe = textwrap.dedent(
            """
            import os, sys
            for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
                os.environ.pop(name, None)
            sys.path.insert(0, {root!r})
            import nhsd.util.i18n as i18n
            i18n._("first lookup")
            banned = sorted({{"textual", "rich", "locale"}} & {{m.split(".")[0] for m in sys.modules}})
            assert not banned, f"the helper reached into the UI or locale machinery: {{banned}}"
            assert type(i18n._domain) is gettext.NullTranslations
            print("BUDGET_OK")
            """
        ).format(root=str(PROJECT_ROOT))
        result = subprocess.run(
            [sys.executable, "-c", "import gettext\n" + probe],
            cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUDGET_OK", result.stdout)

    def test_no_catalogue_every_mark_returns_its_own_text(self):
        domain = i18n.reset_domain()
        self.assertIs(type(domain), gettext.NullTranslations)  # strict: GNU is a subclass
        for text in (
            MARKED_QUIT,
            "Settings",
            "Move to trash",
            "Quit nhsd?",
            "session menu",
            "tile this workspace / float it back (restores every saved rectangle)",
        ):
            self.assertEqual(i18n._(text), text)

    def test_no_catalogue_ngettext_keeps_the_english_singular_plural_split(self):
        i18n.reset_domain()
        self.assertEqual(i18n.ngettext("{count} file", "{count} files", 1), "{count} file")
        self.assertEqual(i18n.ngettext("{count} file", "{count} files", 2), "{count} files")
        self.assertEqual(i18n.ngettext("{count} file", "{count} files", 0), "{count} files")

    def test_c_locale_never_loads_a_catalogue(self):
        """gettext's own rule, inherited (delivered note §"LANGUAGE/LC_MESSAGES"): C loads nothing."""
        self.install(self.user_locale, "C", mo_bytes({MARKED_QUIT: FR_QUIT}))
        self.install(self.user_locale, "POSIX", mo_bytes({MARKED_QUIT: FR_QUIT}))
        self.language()
        os.environ["LANG"] = "C"
        self.assertIs(type(i18n.reset_domain()), gettext.NullTranslations)
        self.assertEqual(i18n._(MARKED_QUIT), MARKED_QUIT)

    def test_unknown_language_without_catalogue_is_identity(self):
        self.language("xx")
        self.assertIs(type(i18n.reset_domain()), gettext.NullTranslations)
        self.assertEqual(i18n._("Rename"), "Rename")


class CorruptCatalogueFallbackTest(CatalogueTestCase):
    """A bad catalogue is data, never a crash (§6: never brick the only UI)."""

    def assert_identity_fallback(self, payload: bytes) -> None:
        self.install(self.user_locale, "fr", payload)
        self.language("fr")
        domain = i18n.reset_domain()
        self.assertIs(type(domain), gettext.NullTranslations)  # strict: GNU is a subclass
        self.assertEqual(i18n._("Settings"), "Settings")

    def test_empty_file_falls_back(self):
        self.assert_identity_fallback(b"")

    def test_garbage_file_falls_back(self):
        self.assert_identity_fallback(b"not a catalogue at all - just bytes")

    def test_truncated_catalogue_falls_back(self):
        self.assert_identity_fallback(mo_bytes({MARKED_QUIT: FR_QUIT})[:12])

    def test_wrong_magic_falls_back(self):
        good = bytearray(mo_bytes({MARKED_QUIT: FR_QUIT}))
        good[:4] = b"MOO!"
        self.assert_identity_fallback(bytes(good))

    def test_a_corrupt_user_catalogue_does_not_hide_a_healthy_system_one(self):
        """Candidate order survives unreadable entries: the next readable catalogue is used."""
        self.install(self.user_locale, "fr", b"\x00\x01\x02garbage")
        self.install(self.sys1_locale, "fr", mo_bytes({MARKED_QUIT: FR_QUIT}))
        self.language("fr")
        self.assertEqual(i18n.reset_domain().gettext(MARKED_QUIT), FR_QUIT)

    def test_desktop_starts_with_a_corrupt_catalogue(self):
        """`python -c "import nhsd.app"` with a broken catalogue in place — the P0 gate's own shape."""
        self.install(self.user_locale, "fr", b"garbage")
        env = dict(os.environ)
        env["LANGUAGE"] = "fr"
        result = subprocess.run(
            [sys.executable, "-c", "import nhsd.app; print('STARTS_OK')"],
            cwd=str(PROJECT_ROOT), env=env, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("STARTS_OK", result.stdout)


class CatalogueTranslationTest(CatalogueTestCase):
    """A `.mo` on the lookup path actually changes the answer — both lookup forms."""

    def test_singular_lookup_translates(self):
        self.install(self.user_locale, "fr", mo_bytes({MARKED_QUIT: FR_QUIT, "Settings": FR_SETTINGS}))
        self.language("fr")
        i18n.reset_domain()
        self.assertEqual(i18n._(MARKED_QUIT), FR_QUIT)
        self.assertEqual(i18n._("Settings"), FR_SETTINGS)

    def test_plural_lookup_translates_both_forms(self):
        self.install(
            self.user_locale,
            "fr",
            mo_bytes(
                {},
                plurals={("{count} file", "{count} files"): ("1 fichier", "{count} fichiers")},
            ),
        )
        self.language("fr")
        i18n.reset_domain()
        self.assertEqual(i18n.ngettext("{count} file", "{count} files", 1), "1 fichier")
        self.assertEqual(i18n.ngettext("{count} file", "{count} files", 4), "{count} fichiers")

    def test_partial_catalogue_falls_through_to_english_per_string(self):
        self.install(self.user_locale, "fr", mo_bytes({MARKED_QUIT: FR_QUIT}))
        self.language("fr")
        i18n.reset_domain()
        self.assertEqual(i18n._(MARKED_QUIT), FR_QUIT)
        self.assertEqual(i18n._("Rename"), "Rename")  # not in the catalogue ⇒ identity, per entry

    def test_requested_language_selects_the_matching_catalogue(self):
        self.install(self.user_locale, "fr", mo_bytes({MARKED_QUIT: FR_QUIT}))
        self.install(self.user_locale, "de", mo_bytes({MARKED_QUIT: "nhsd beenden"}))
        self.language("de")
        i18n.reset_domain()
        self.assertEqual(i18n._(MARKED_QUIT), "nhsd beenden")


class LocaleResolutionTest(CatalogueTestCase):
    """The documented lookup: locale dirs from the XDG rules, languages from gettext's chain."""

    def test_locale_dirs_are_user_data_then_xdg_data_dirs(self):
        self.assertEqual(
            i18n.locale_dirs(),
            [str(self.user_locale), str(self.sys1_locale), str(self.sys2_locale)],
        )

    def test_unset_xdg_falls_back_to_the_spec_defaults_under_home(self):
        os.environ.pop("XDG_DATA_HOME", None)
        os.environ.pop("XDG_DATA_DIRS", None)
        home = Path(os.environ["HOME"])
        dirs = i18n.locale_dirs()
        self.assertEqual(dirs[0], str(home / ".local" / "share" / "locale"))
        self.assertEqual(dirs[1:], ["/usr/local/share/locale", "/usr/share/locale"])

    def test_relative_or_empty_entries_are_invalid_and_ignored(self):
        os.environ["XDG_DATA_HOME"] = "relative/nope"
        os.environ["XDG_DATA_DIRS"] = f":junk:{self._tmp / 'sys1'}:{self._tmp / 'sys2'}:"
        dirs = i18n.locale_dirs()
        self.assertEqual(dirs[0], str(Path(os.environ["HOME"]) / ".local" / "share" / "locale"))
        self.assertEqual(dirs[1:], [str(self.sys1_locale), str(self.sys2_locale)])

    def test_user_catalogue_beats_the_system_catalogue(self):
        self.install(self.user_locale, "fr", mo_bytes({MARKED_QUIT: "user wins"}))
        self.install(self.sys1_locale, "fr", mo_bytes({MARKED_QUIT: "system loses"}))
        self.language("fr")
        self.assertEqual(i18n.reset_domain().gettext(MARKED_QUIT), "user wins")

    def test_xdg_data_dirs_order_is_searched_first_hit_wins(self):
        self.install(self.sys2_locale, "fr", mo_bytes({MARKED_QUIT: "second entry"}))
        self.install(self.sys1_locale, "fr", mo_bytes({MARKED_QUIT: "first entry"}))
        self.language("fr")
        self.assertEqual(i18n.reset_domain().gettext(MARKED_QUIT), "first entry")

    def test_language_priority_list_prefers_the_first_available(self):
        self.install(self.user_locale, "fr", mo_bytes({MARKED_QUIT: FR_QUIT}))
        self.language("de:fr")  # de asked first but has no catalogue: fr answers (gettext LANGUAGE)
        self.assertEqual(i18n.reset_domain().gettext(MARKED_QUIT), FR_QUIT)
        self.install(self.user_locale, "de", mo_bytes({MARKED_QUIT: "nhsd beenden"}))
        self.assertEqual(i18n.reset_domain().gettext(MARKED_QUIT), "nhsd beenden")

    def test_lc_messages_and_lang_are_the_documented_fallbacks(self):
        self.install(self.user_locale, "fr", mo_bytes({MARKED_QUIT: FR_QUIT}))
        self.language()
        os.environ["LC_MESSAGES"] = "fr"
        self.assertEqual(i18n.reset_domain().gettext(MARKED_QUIT), FR_QUIT)
        self.language()
        os.environ["LANG"] = "fr"
        self.assertEqual(i18n.reset_domain().gettext(MARKED_QUIT), FR_QUIT)

    def test_lc_all_sits_between_language_and_lc_messages(self):
        """gettext's own chain: LANGUAGE > LC_ALL > LC_MESSAGES > LANG, first set wins."""
        self.install(self.user_locale, "fr", mo_bytes({MARKED_QUIT: FR_QUIT}))
        self.install(self.user_locale, "de", mo_bytes({MARKED_QUIT: "nhsd beenden"}))
        self.language()
        os.environ["LC_ALL"] = "de"
        os.environ["LC_MESSAGES"] = "fr"
        self.assertEqual(i18n.reset_domain().gettext(MARKED_QUIT), "nhsd beenden")

    def test_alias_expansion_follows_gettext_not_a_custom_rule(self):
        """`fr_FR` must find the `fr` catalogue the way gettext does, with no invented fallback here."""
        self.install(self.user_locale, "fr", mo_bytes({MARKED_QUIT: FR_QUIT}))
        self.language("fr_FR")
        self.assertEqual(i18n.reset_domain().gettext(MARKED_QUIT), FR_QUIT)

    def test_resolution_is_isolated_from_the_host(self):
        """Only the patched temp dirs are searched, and the answer can only be the fixture's."""
        self.language("fr")
        self.install(self.user_locale, "fr", mo_bytes({MARKED_QUIT: FR_QUIT}))
        domain = i18n.reset_domain()
        self.assertEqual(domain.gettext(MARKED_QUIT), FR_QUIT)
        self.assertEqual(domain.gettext("Settings"), "Settings")  # nothing else can answer
        outside = [d for d in i18n.locale_dirs() if not d.startswith(str(self._tmp))]
        self.assertEqual(outside, [])

    def test_debian_langpack_hardcode_cannot_hold_our_domain(self):
        """Isolation precondition: Python's `gettext.find` also probes /usr/share/locale-langpack.

        That path is outside XDG control; it can only ever hold *packaged* domains, and P21 ships
        no catalogue — so `nhsd.mo` must not exist there for the suite's identity claim to hold.
        """
        path = Path("/usr/share/locale-langpack")
        if path.is_dir():
            found = list(path.glob(f"*/LC_MESSAGES/{DOMAIN}.mo"))
            self.assertEqual(found, [], f"host langpack carries the test domain: {found}")


class DynamicDataSafetyTest(CatalogueTestCase):
    """Templates translate; data is inserted after — and never as a lookup key."""

    def test_dynamic_path_survives_a_translated_template_byte_for_byte(self):
        template = "{path}: could not write the session file"
        self.install(self.user_locale, "fr", mo_bytes({template: f"FR {{path}} EN"}))
        self.language("fr")
        i18n.reset_domain()
        out = i18n._(template).format(path=HOSTILE)
        self.assertEqual(out, f"FR {HOSTILE} EN")  # path untouched, its braces not re-expanded
        self.assertIn(HOSTILE, out)

    def test_count_is_a_slot_never_a_key_for_ngettext(self):
        self.install(
            self.user_locale,
            "fr",
            mo_bytes({}, plurals={("{count} file", "{count} files"): ("1 fichier", "{count} fichiers")}),
        )
        self.language("fr")
        i18n.reset_domain()
        for count in (0, 1, 2, 17):
            i18n.ngettext("{count} file", "{count} files", count)  # never raises, never keys on n
        self.assertEqual(
            i18n.ngettext("{count} file", "{count} files", 3).format(count=3), "3 fichiers"
        )

    def test_escaping_still_happens_after_translation(self):
        """The §9/§13 order: translate the template, escape the data, then display.

        The settings view's `_status_text` is the live shape — translated template, escaped path.
        """
        template = "terminal: {capability} · saved to {path}"
        self.install(self.user_locale, "fr", mo_bytes({template: "FR {capability} {path}"}))
        self.language("fr")
        i18n.reset_domain()
        rendered = i18n._(template).format(capability="256", path=escape(HOSTILE))
        self.assertIn(escape(HOSTILE), rendered)  # Rich-inert, and byte-identical to the data
        remainder = rendered.replace(escape(HOSTILE), "")
        self.assertNotIn("[b]weird", remainder)  # the markup never appears unescaped

    def test_settings_status_line_translates_but_path_stays_inert(self):
        """The same order asserted through the real view method, escaping contract intact."""
        from nhsd.apps.settings.view import SettingsView
        from nhsd.settings import default_config

        template = "terminal: {capability} · saved to {path}"
        self.install(self.user_locale, "fr", mo_bytes({template: "FR {capability} {path}"}))
        self.language("fr")
        i18n.reset_domain()

        class ServiceStub:
            path = HOSTILE  # a config path holding markup — the §9 escape case

        class Stub:
            config = default_config()
            theme = None
            config_service = ServiceStub()

        view = SettingsView(Stub())
        text = view._status_text()
        self.assertTrue(text.startswith("[dim]FR "), text)  # translated template, markup wrapper kept
        self.assertIn(escape(HOSTILE), text)  # dynamic path: escaped exactly as pre-P21
        self.assertIn("[/dim]", text)  # closing wrapper survived


class RenderedSurfaceTest(CatalogueTestCase):
    """With a catalogue active, rendered widgets speak the translation — ids/keys untouched."""

    async def test_settings_view_renders_translated_labels_with_unchanged_ids_and_keys(self):
        from textual.app import App

        from nhsd.apps.settings.view import SettingsView, build_rows
        from nhsd.settings import default_config

        self.install(self.user_locale, "fr", mo_bytes({"on": "ACTIVÉ"}))
        self.language("fr")
        i18n.reset_domain()

        class Stub:
            config = default_config()
            theme = None
            notify = None
            config_service = None

        class Harness(App[None]):
            ENABLE_COMMAND_PALETTE = False

            async def on_mount(self) -> None:
                await self.screen.mount(SettingsView(Stub()))

        app = Harness()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            view = app.query_one(SettingsView)
            bool_rows = [entry.row for entry in build_rows(view._config) if entry.row and entry.row.kind is bool]
            self.assertTrue(bool_rows)
            for row in bool_rows:
                self.assertEqual(view._display(row, True), "ACTIVÉ")  # translated option label
                self.assertEqual(view._display(row, False), "off")  # unmarked key ⇒ identity
            # ids and schema keys are *not* translated, with or without a catalogue:
            self.assertTrue(app.query_one("#settings-list"))
            self.assertTrue(app.query_one("#settings-note"))
            ids = [child.id for child in view.query("ListView > ListItem") if child.id]
            self.assertTrue(ids, "rows lost their ids under a catalogue")
            self.assertTrue(all(i.startswith("row-") for i in ids), ids)
            row_keys = {entry.row.key for entry in build_rows(view._config) if entry.row}
            self.assertIn("show_clock", row_keys)
            self.assertIn("min_cols", row_keys)

    async def test_notification_tray_severity_names_translate_and_data_stays_escaped(self):
        from nhsd.services.notify import Notification, Severity
        from nhsd.widgets.notifications import notification_row

        self.install(self.user_locale, "fr", mo_bytes({"error": "ERREUR"}))
        self.language("fr")
        i18n.reset_domain()
        note = Notification(
            id=1, title="[b]naughty[/b]", body="x", severity=Severity.ERROR, source="s", at=0.0
        )
        row = notification_row(note, unread=True)
        self.assertIn("ERREUR", row)  # the severity *name* translated
        self.assertIn("\\[b]naughty\\[/b]", row)  # the title is still escaped data
        self.assertNotIn("[b]naughty[/b]", row)
        # unmarked severities fall through to their raw value (the dict is a lookup, not a whitelist):
        info = Notification(id=2, title="t", body="", severity=Severity.INFO, source="", at=0.0)
        self.assertIn("info", notification_row(info, unread=False))

    def test_power_confirmation_template_keeps_the_hostname_as_data(self):
        from nhsd.shell.workspace import power_confirmation_text

        self.install(self.user_locale, "fr", mo_bytes({"Reboot {host}?": "Redemarrer {host} ?"}))
        self.language("fr")
        i18n.reset_domain()
        title, _body = power_confirmation_text("reboot", HOSTILE)
        self.assertEqual(title, f"Redemarrer {HOSTILE} ?")  # host inserted, never looked up

    def test_bindings_keys_settings_values_and_argv_survive_a_catalogue(self):
        """Gate 9: the machine-facing half of every marked site is untouched by translation."""
        self.install(
            self.user_locale,
            "fr",
            mo_bytes(
                {
                    "Restart the desktop": "Redemarrer le bureau",
                    "Suspend the machine": "Suspendre la machine",
                }
            ),
        )
        self.language("fr")
        i18n.reset_domain()

        from nhsd.apps.settings.view import build_rows
        from nhsd.settings import default_config
        from nhsd.shell.workspace import SESSION_CHOICES, WorkspaceScreen

        # Translated where it is prose:
        labels = {label for _value, _key, label in SESSION_CHOICES}  # frozen at import: English
        self.assertTrue(all(isinstance(label, str) for label in labels))
        keys = {binding.key for binding in WorkspaceScreen.BINDINGS}
        self.assertIn("tab", keys)  # delivered key sequences are untouched
        self.assertIn("ctrl+shift+home", keys)
        # C2 retarget (named): `ctrl+backslash` was freed by R1; `ctrl+t` (the surviving rail)
        # carries the same proof — key names are machine identifiers, never translated.
        self.assertIn("ctrl+t", keys)
        # Never translated: the values behind the labels, and the schema keys.
        values = {value for value, _key, _label in SESSION_CHOICES}
        self.assertEqual(values, {"restart", "suspend", "reboot", "poweroff"})
        row_keys = {entry.row.key for entry in build_rows(default_config()) if entry.row}
        self.assertIn("show_clock", row_keys)


class FreshProcessEndToEndTest(unittest.TestCase):
    """The launch-time path: env + catalogue *before* import, real Help window rendered headless.

    Import-time marks (Binding descriptions, the `shell/actions.py` help table,
    `SettingsView.NOTE`/`LIVE`) resolve when
    the module is first imported — which, for the desktop, is startup under the user's own
    environment. A fresh interpreter with `LANGUAGE=fr` and a `.mo` on the XDG path is therefore
    the honest end-to-end proof that a marked help string and a settings label come out
    translated on a real render, and that the same render still carries the machine-facing keys.
    """

    def setUp(self) -> None:
        self._tmp = Path(tempfile.mkdtemp(prefix="nhsd-i18n-e2e-"))
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.user_locale = self._tmp / "user-data" / "locale"
        mo_dir(self.user_locale, "fr")
        (self.user_locale / "fr" / "LC_MESSAGES" / f"{DOMAIN}.mo").write_bytes(
            mo_bytes(
                {
                    MARKED_QUIT: FR_QUIT,
                    "live": FR_LIVE,
                    # The window-title msgid: the redesigned panel renamed the *display* string
                    # ("Control Panel") while id/keys stayed `settings`; the catalogue follows.
                    "Control Panel": FR_SETTINGS,
                    "close a prompt, a dialog or a menu": "fermer une invite, une boite ou un menu",
                    # §11 P23 item H: the whole-sentence msgids the sweep introduced — the
                    # catalogue answer is keyed by the FULL sentence, which is the point.
                    "Copy done — {files}, {bytes} bytes": "Copie terminee — {files}, {bytes} octets",
                    "{kind} · applied live · esc cancels": "{kind} · applique en direct · esc annule",
                }
            )
        )

    def _env(self) -> dict[str, str]:
        return {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self._tmp / "home"),
            "XDG_DATA_HOME": str(self._tmp / "user-data"),
            "XDG_DATA_DIRS": "",
            "LANGUAGE": "fr",
        }

    def test_startup_with_catalogue_translates_the_marked_surfaces(self):
        script = textwrap.dedent(
            """
            import gettext, sys
            sys.path.insert(0, {root!r})
            from nhsd.util import i18n
            from nhsd.app import NhsdApp
            from nhsd.shell import actions
            from nhsd.shell.workspace import WorkspaceScreen
            from nhsd.apps.help.view import render_sheet
            from nhsd.apps.settings import view as settings_view
            from nhsd.shell.workspace import SESSION_CHOICES

            # The domain resolved at startup is the catalogue, not the identity.
            assert isinstance(i18n._domain, gettext.GNUTranslations), i18n._domain

            # (1) the help table: the marked string in the real rendered sheet, translated at
            # startup. C4 retarget (named): the overlay is retired, so the import-time surface is
            # `shell/actions.py:table()` plus the Help view's renderer — the same two objects the
            # window composes from, and the same msgid (`nhsd/app.py`'s own binding description).
            table = actions.table(NhsdApp, WorkspaceScreen)
            body = render_sheet("desktop", 60, sources=(NhsdApp, WorkspaceScreen))
            assert {quit_fr!r} in body, body
            assert {quit_en!r} not in body, "english survived next to the catalogue answer"

            # (2) settings labels: an import-time tag constant and the class-level window title.
            assert settings_view.LIVE == {live_fr!r}, settings_view.LIVE
            assert settings_view.SettingsView.window_title == {settings_fr!r}

            # (3) the machine-facing half is untouched: choice values, help keys.
            assert {{value for value, _key, _label in SESSION_CHOICES}} == {{
                "restart", "suspend", "reboot", "poweroff",
            }}
            assert table[0][0] == "q"
            assert all(isinstance(key, str) for key, _label in table)

            print("E2E_OK")
            """
        ).format(
            root=str(PROJECT_ROOT),
            quit_fr=FR_QUIT,
            quit_en=MARKED_QUIT,
            live_fr=FR_LIVE,
            settings_fr=FR_SETTINGS,
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(PROJECT_ROOT), env=self._env(), capture_output=True, text=True, timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("E2E_OK", result.stdout)

    def test_startup_renders_the_help_window_translated(self):
        """The real surface, the real launch environment, the real widget.

        C4 retarget (named, same strength): this used to push `KeyHelpScreen` into a throwaway app.
        It now opens the Help **app** through the registry on a live `NhsdApp` and reads the pane the
        window itself painted — a strictly bigger proof (the whole window path: registry, factory,
        WM, rail, pane), and the only path a user has left to this content.
        """
        script = textwrap.dedent(
            """
            import asyncio, sys
            sys.path.insert(0, {root!r})
            from textual.widgets import Static
            from nhsd.app import NhsdApp

            async def main():
                app = NhsdApp()
                async with app.run_test(size=(100, 40)) as pilot:
                    await pilot.pause()
                    record = await app.screen.context.open_app("help")
                    assert record is not None, "the registry did not open the help window"
                    text = ""
                    for _ in range(60):
                        await pilot.pause()
                        node = app.screen.query_one("#help-body", Static)
                        content = node.content
                        text = getattr(content, "plain", None) or str(content)
                        if text.strip():
                            break
                    return text, type(app.screen).__name__

            text, screen = asyncio.run(main())
            assert screen == "WorkspaceScreen", screen
            assert {quit_fr!r} in text, text
            assert {quit_en!r} not in text, text
            assert "ctrl+shift+home" in text, "delivered keys must survive translation"
            assert "maximise" in text, "the keyless §14 row must reach the rendered sheet"
            print("RENDER_OK")
            """
        ).format(root=str(PROJECT_ROOT), quit_fr=FR_QUIT, quit_en=MARKED_QUIT)
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(PROJECT_ROOT), env=self._env(), capture_output=True, text=True, timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("RENDER_OK", result.stdout)


    def test_whole_sentence_msgids_resolve_as_full_entries(self):
        """§11 P23 item H: the sentences the sweep introduced are looked up WHOLE.

        P21 recorded that `{verb}`/`{applies}`-style templates let a translator reorder only
        the slots around them; the files-job and settings-prompt sentences are now complete
        msgids, proven here in a fresh interpreter with a catalogue: the whole-sentence key
        returns the whole-sentence answer, and the import-time settings dict is keyed by the
        translated tag it is looked up with.
        """
        script = textwrap.dedent(
            """
            import sys
            sys.path.insert(0, {root!r})
            from nhsd.util.i18n import _
            from nhsd.apps.settings import view as settings_view

            assert _({copy_key!r}) == {copy_fr!r}, _("Copy done — {{files}}, {{bytes}} bytes")
            prompt = settings_view._PROMPT_QUESTIONS[settings_view.LIVE]
            assert prompt == {prompt_fr!r}, prompt
            assert prompt.format(kind="int") == {prompt_fr_int!r}
            print("SENTENCES_OK")
            """
        ).format(
            root=str(PROJECT_ROOT),
            copy_key="Copy done — {files}, {bytes} bytes",
            copy_fr="Copie terminee — {files}, {bytes} octets",
            prompt_fr="{kind} · applique en direct · esc annule",
            prompt_fr_int="int · applique en direct · esc annule",
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(PROJECT_ROOT), env=self._env(), capture_output=True, text=True, timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SENTENCES_OK", result.stdout)


class WholeSentenceGuardTest(unittest.TestCase):
    """The standing guard behind item H: no marked template embeds a translated fragment.

    P21 recorded three sites whose `_()` msgids held a *translated* fragment in a slot — the
    Copy/Move verbs, the settings applies tag, the tiling reason. The fix moved the grammar
    into whole-sentence msgids; this guard keeps it there. `{verb}` and `{applies}` name no
    machine data anywhere in the package, so a template holding either is by construction
    composing a fragment — both are banned in every literal `_()` argument, package-wide.
    The tiling reason is pinned positively: its two whole sentences are required literals in
    `shell/workspace.py` below. (Slot names like `{reason}` elsewhere — "model stopped
    ({reason})" in the terminal — echo machine facts, never marked strings, which is why the
    negative half of this guard targets the fragment vocabulary, not every slot.) The AST-
    literal rule of `I18nMarkingTest` in `test_architecture` still governs the marking form.
    """

    FRAGMENT_SLOTS = ("{verb}", "{applies}")

    def _sources(self):
        import ast as _ast

        for path in sorted((PROJECT_ROOT / "nhsd").rglob("*.py")):
            yield path, _ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    def _marked_literals(self):
        import ast as _ast

        for path, tree in self._sources():
            for node in _ast.walk(tree):
                if not isinstance(node, _ast.Call):
                    continue
                func = node.func
                name = getattr(func, "id", None) or getattr(func, "attr", None)
                if name not in {"_", "ngettext"}:
                    continue
                for arg in node.args:
                    if isinstance(arg, _ast.Constant) and isinstance(arg.value, str):
                        yield path, arg.value

    def test_no_marked_template_embeds_a_translated_fragment_slot(self):
        for path, msgid in self._marked_literals():
            for slot in self.FRAGMENT_SLOTS:
                self.assertNotIn(
                    slot, msgid,
                    f"{path}: marked template {msgid!r} composes a translated fragment into "
                    f"{slot!r} — §11 P23 closed this class; use whole-sentence msgids",
                )

    def test_the_three_recorded_sites_mark_whole_sentences(self):
        literals = {str(path): set() for path, _ in self._marked_literals()}
        for path, msgid in self._marked_literals():
            literals[str(path)].add(msgid)
        required = {
            "nhsd/apps/files/view.py": {
                "Copy cancelled{detail}; nothing was completed",
                "Move cancelled{detail}; nothing was completed",
                "Copy done — {files}, {bytes} bytes",
                "Move done — {files}, {bytes} bytes",
            },
            "nhsd/apps/settings/view.py": {
                "{kind} · applied live · esc cancels",
                "{kind} · applied new window · esc cancels",
                "{kind} · applied new launch · esc cancels",
                "{kind} · applied restart · esc cancels",
            },
            "nhsd/shell/workspace.py": {
                "1-4 or letter picks · enter restarts · esc cancels",
                "Restart the desktop or request a machine power action. Power actions require "
                "individual confirmation and never use privilege escalation.",
                "tiling is over capacity: this desktop tiles {fits} windows at the {cols}×{rows} "
                "minimum and {wanted} are visible. Close or minimise one, or grow the terminal — "
                "the grid applies itself on the next change. Nothing was moved",
                "tiling refused: this desktop tiles {fits} windows at the {cols}×{rows} minimum "
                "and {wanted} are visible. Close or minimise one, or grow the terminal — the "
                "grid applies itself on the next change. Nothing was moved",
            },
        }
        for relative, msgids in required.items():
            missing = msgids - literals[str(PROJECT_ROOT / relative)]
            self.assertFalse(missing, f"{relative} lost whole-sentence msgids: {missing}")

    def test_english_renders_byte_identical_to_the_old_fragments(self):
        # The identity promise P23 makes while changing the *structure*: the sentences above,
        # formatted, equal exactly what the fragment compositions used to render.
        from nhsd.util.i18n import _

        for verb in ("Copy", "Move"):
            self.assertEqual(
                _("{v} cancelled{{detail}}; nothing was completed".format(v=verb)).format(detail=""),
                f"{verb} cancelled; nothing was completed",
            )
            self.assertEqual(
                _("{v} done — {{files}}, {{bytes}} bytes".format(v=verb)).format(
                    files="2 files", bytes="1,024"
                ),
                f"{verb} done — 2 files, 1,024 bytes",
            )
        from nhsd.apps.settings.view import LIVE, NEW_LAUNCH, NEW_WINDOW, RESTART, _PROMPT_QUESTIONS

        for tag in (LIVE, NEW_WINDOW, NEW_LAUNCH, RESTART):
            self.assertEqual(
                _PROMPT_QUESTIONS[tag].format(kind="int"),
                f"int · applied {tag} · esc cancels",
                f"the prompt for tag {tag!r} drifted from the composed English",
            )


if __name__ == "__main__":
    unittest.main()
