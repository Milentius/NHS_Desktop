"""§11 P17 — the apt service: recorded output in, bounded data out; commands composed, never driven.

The gate this file has to answer, item by item:

* **parsing of real captured `apt`/`dpkg-query` output** (`tests/fixtures/apt/`, whose exact argv is
  recorded in that directory's README): installed rows, a simulated upgrade plan, `apt-cache search`
  lines and `apt-cache show` stanzas — plus the empty, missing-field, translated-heading,
  invalid-UTF-8, control-character, markup-looking, oversized-field and huge-result-set cases;
* **the bounds hold**: at most `MAX_ROWS` records per query, `MAX_FIELD_CHARS` per field,
  `MAX_STANZAS` detail records, `MAX_LINES_PER_RECORD`/`MAX_BYTES_PER_RECORD` of description body,
  and the capture window's own truncation reported as `capped` with both numbers (§8);
* **empty and failed are different answers**, decided on documented exit codes (`dpkg-query(1)`'s
  0/1/2, `apt-get(8)`'s 0/100), never on a translated sentence (§9);
* **argv, always argv**: every recorded vector is a list of tokens — no `sh`, no `-c`, no `sudo`, no
  `--assume-yes` — and no user text anywhere except a bracket-escaped pattern or a validated name;
* **the action paths compose and never drive an elevated command**: exact argv for install, upgrade
  and remove, hostile names refused before anything is built, the refusal surfaced as the exact
  `sudo apt …` *text* in the report, and that text provably absent from every vector the launcher was
  handed. A desktop running as root attempts nothing at all.

Nothing here reads the host's package database: every output is a fixture, and every real child
process is a `python -c` that prints one.
"""

from __future__ import annotations

import asyncio
import unittest
from collections import deque
from pathlib import Path
from typing import Optional, Sequence

from nhsd.services.apt import (
    FIELD_SEP,
    MAX_BYTES_PER_RECORD,
    MAX_DEPENDS,
    MAX_FIELD_CHARS,
    MAX_LINES_PER_RECORD,
    MAX_ROWS,
    MAX_STANZAS,
    MAX_SUMMARY_CHARS,
    PAGE_COUNT,
    PAGES,
    QUERY_SECONDS,
    SEARCH_TERM,
    SHOW_FIELDS,
    ActionRun,
    AptService,
    AptTools,
    PackageRow,
    action_argv,
    action_command,
    action_outcome,
    action_plan,
    clip,
    decode,
    detail_argv,
    dpkg_show_argv,
    installed_label,
    installed_patterns,
    literal_pattern,
    may_attempt,
    message,
    parse_control_records,
    parse_dpkg_rows,
    parse_plan_rows,
    parse_search_rows,
    plan_argv,
    plan_state,
    rank_rows,
    require_name,
    search_argv,
    split_lines,
    status_words,
)
from nhsd.services.launcher import Launch, LauncherService, ProcessState
from nhsd.settings import LauncherSettings
from nhsd.util.text import strip_control
from tests.helpers import ServiceHarness, python_command

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "apt"
OUTPUT_LINES = 500  # `LauncherSettings.output_lines`' default: the window size the parsers live under


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8", errors="replace")


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def counted_lines(text: str) -> list[str]:
    """The lines one newline-terminated block contains, exactly as `launcher._pump` counts them.

    A trailing `\n` ends the last line; it is not an extra empty one. Getting this wrong by one is
    how a fixture double starts reporting 140 lines for a 139-line capture, so the helper is shared
    by the ring fill and the produced count.
    """
    lines = split_lines(text)
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def row_line(name: str, version: str = "1.0", abbrev: str = "ii ", arch: str = "all",
             section: str = "misc") -> str:
    return FIELD_SEP.join((name, version, abbrev, arch, section)) + "\n"


def absorb(text: str, *, cap: int = OUTPUT_LINES, line_bytes: int = 512) -> deque:
    """Fill a `Launch` stdout ring the way `launcher._absorb` does.

    The double is deliberately not nicer than the real path: every line arrives with control
    characters already stripped and the length already capped — which is exactly why the record
    separator is a printable `%%` rather than a tab. `tests/test_packagesperf.py` runs the same
    fixtures through the *real* door.
    """
    buffer: deque = deque(maxlen=cap)
    for line in counted_lines(text):
        buffer.append(strip_control(line)[:line_bytes])
    return buffer


class RecordingLauncher:
    """A `LauncherService` double that hands back real `Launch` records and never spawns."""

    def __init__(
        self,
        responses: Optional[Sequence[tuple[int, str, str]]] = None,
        *,
        hang: bool = False,
        spawn_error: Optional[str] = None,
        spawn_error_programs: Sequence[str] = (),
    ) -> None:
        self._responses = list(responses) if responses else [(0, "", "")]
        self.hang = hang
        # `spawn_error` models a program that never started; `spawn_error_programs` says *which*
        # programs are missing, so a test can have a working `dpkg-query` and no `apt` (§6).
        self.spawn_error = spawn_error
        self.spawn_error_programs = tuple(spawn_error_programs)
        self.vectors: list[tuple[str, ...]] = []
        self.titles: list[str] = []
        self.stopped: list[tuple[str, ...]] = []
        self.killed: list[tuple[str, ...]] = []
        self.forgotten: list[int] = []
        self._next = 0

    async def launch(self, argv, *, title: str = "") -> Launch:
        vector = tuple(str(part) for part in argv)
        self.vectors.append(vector)
        self.titles.append(title)
        self._next += 1
        launch = Launch(
            id=self._next,
            argv=vector,
            title=title or "tool",
            stdout=deque(maxlen=OUTPUT_LINES),
            stderr=deque(maxlen=OUTPUT_LINES),
        )
        if self.spawn_error is not None and (
            not self.spawn_error_programs or vector[0] in self.spawn_error_programs
        ):
            # The launcher's own `FAILED` shape: the program never started (§5).
            launch.state = ProcessState.FAILED
            launch.error = self.spawn_error
            launch.ended_at = launch.started_at
            return launch
        if self.hang:
            return launch  # RUNNING until the service stops it: never awaited to completion
        exit_code, out, err = self._responses[min(self._next - 1, len(self._responses) - 1)]
        launch.stdout = absorb(out)
        launch.stderr = absorb(err)
        launch.produced_out = len(counted_lines(out))
        launch.produced_err = len(counted_lines(err))
        launch.exit_code = exit_code
        launch.state = ProcessState.EXITED
        launch.ended_at = launch.started_at
        return launch

    async def await_exit(self, launch: Launch, *, timeout: float = 5.0) -> bool:
        return not launch.alive

    async def stop(self, launch: Launch, *, grace: Optional[float] = None) -> Launch:
        self.stopped.append(launch.argv)
        launch.state = ProcessState.STOPPED
        return launch

    async def kill(self, launch: Launch) -> Launch:
        self.killed.append(launch.argv)
        return launch

    def forget(self, launch_id: int) -> bool:
        self.forgotten.append(launch_id)
        return True

    def get(self, launch_id: int) -> None:
        return None


def make_service(
    responses: Sequence[tuple[int, str, str]],
    *,
    tools: Optional[AptTools] = None,
    seconds: Optional[float] = None,
    hang: bool = False,
    spawn_error: Optional[str] = None,
    spawn_error_programs: Sequence[str] = (),
) -> tuple[AptService, RecordingLauncher]:
    launcher = RecordingLauncher(
        responses, hang=hang, spawn_error=spawn_error,
        spawn_error_programs=spawn_error_programs,
    )
    budget = {} if seconds is None else {
        "query_seconds": seconds, "plan_seconds": seconds, "action_seconds": seconds
    }
    return AptService(launcher, tools or AptTools(), **budget), launcher


class InstalledParseTest(unittest.TestCase):
    def test_real_records_parse_to_named_rows(self):
        rows, malformed = parse_dpkg_rows(fixture_text("installed_range.txt"))
        self.assertEqual(malformed, 0, "a real page of dpkg records is not a page of garbage")
        self.assertEqual(len(rows), 139)
        self.assertEqual((rows[0].name, rows[0].version, rows[0].state), ("aalib1", "", "not-installed"))
        adbd = next(row for row in rows if row.name == "adbd")
        self.assertEqual(
            (adbd.version, adbd.abbrev, adbd.arch, adbd.section), ("34.0.5-12", "ii", "arm64", "utils")
        )
        self.assertTrue(adbd.present and not rows[0].present)
        self.assertEqual(sum(1 for row in rows if row.present), 46, "the a–c page really holds 46")

    def test_missing_fields_stay_missing(self):
        rows, _ = parse_dpkg_rows(fixture_text("installed_range.txt"))
        absent = next(row for row in rows if row.name == "aalib1")
        self.assertEqual((absent.version, absent.arch, absent.section), ("", "", ""))
        no_section = next(row for row in rows if row.name == "adbd")
        self.assertEqual(no_section.section, "utils")
        glued = parse_dpkg_rows(row_line("nosection", section=""))[0][0]
        self.assertEqual(glued.section, "")
        self.assertEqual(glued.state, "installed", "an empty last field is still a complete record")

    def test_the_status_table_is_transcribed_not_invented(self):
        self.assertEqual(status_words("ii  "), ("ii", "installed"))
        self.assertEqual(status_words("hi "), ("hi", "installed"))
        self.assertEqual(status_words("un "), ("un", "not-installed"))
        self.assertEqual(status_words("rc "), ("rc", "config-files"))
        self.assertEqual(status_words("iHR"), ("iHR", "half-installed+R"), "the error flag is shown")
        self.assertEqual(status_words("??"), ("??", "unknown"))
        self.assertEqual(status_words(""), ("", "unknown"))
        self.assertEqual(status_words("\x1bii"), ("ii", "installed"), "an escaped code is stripped first")

    def test_empty_output_is_not_an_error(self):
        self.assertEqual(parse_dpkg_rows(fixture_text("empty.txt")), ([], 0))

    def test_only_the_documented_record_shape_becomes_a_row(self):
        rows, malformed = parse_dpkg_rows(
            "no-separator-line\n"
            + row_line("ok")
            + row_line("", arch="arm64")
        )
        self.assertEqual([row.name for row in rows], ["ok"])
        self.assertEqual(malformed, 2, "a headless record and an unnamed one are counted, not guessed")

    def test_an_extra_separator_cannot_add_a_field(self):
        # A hostile record that sprays the separator still yields one row with five clipped fields.
        rows, malformed = parse_dpkg_rows(f"a{FIELD_SEP}1.0{FIELD_SEP}ii {FIELD_SEP}all{FIELD_SEP}m%%i%%s%%scam\n")
        self.assertEqual(malformed, 0)
        self.assertEqual(rows[0].name, "a")
        self.assertTrue(rows[0].section.startswith("m"))


class UpgradePlanParseTest(unittest.TestCase):
    def test_nothing_upgradable_is_a_clean_empty_answer(self):
        rows, malformed = parse_plan_rows(fixture_text("upgradable_none.txt"))
        self.assertEqual(rows, [])
        self.assertEqual(malformed, 0, "apt's own NOTE banner is narration, not a bad record")
        self.assertEqual(plan_state(0, rows), ("empty", ""))

    def test_the_upgrade_line_grammar_is_parsed_with_spaces_in_the_origin(self):
        rows, malformed = parse_plan_rows(fixture_text("upgradable_plan.txt"))
        self.assertEqual((malformed, len(rows)), (0, 1))
        row = rows[0]
        self.assertEqual(row.name, "at-spi2-common")
        self.assertEqual(row.version, "2.56.2-1+deb13u2", "the bracketed group is the installed version")
        self.assertEqual(row.candidate, "2.62.0-2~bpo13+1")
        self.assertEqual(row.origin, "Debian Backports:stable-backports [all]", "spaces and brackets inside")
        self.assertEqual((row.kind, row.state, row.upgradable), ("upgrade", "installed", True))

    def test_removal_and_conf_lines_are_classified(self):
        rows, malformed = parse_plan_rows(fixture_text("plan_with_removals.txt"))
        self.assertEqual(malformed, 0)
        kinds = {row.kind for row in rows}
        self.assertIn("removal", kinds, "Remv is a documented part of a simulated plan")
        self.assertNotIn("plan", kinds, "a Conf line repeats an Inst line — never a second package")
        removal = next(row for row in rows if row.kind == "removal")
        self.assertEqual((removal.state, removal.candidate), ("not-installed", ""))
        upgrade = next(row for row in rows if row.kind == "upgrade")
        self.assertTrue(upgrade.candidate)

    def test_a_failed_solve_is_not_reported_as_an_empty_list(self):
        rows, _malformed = parse_plan_rows(fixture_text("plan_solver_error.txt"))
        self.assertEqual(rows, [])
        state, reason = plan_state(100, rows)
        self.assertEqual(state, "failed")
        self.assertIn("100", reason, "apt-get(8): 0 normal, 100 error — the distinction is the gate")

    def test_the_banner_and_translated_noise_never_become_packages(self):
        rows, malformed = parse_plan_rows(fixture_text("unexpected_headings.txt"))
        self.assertEqual(rows, [])
        self.assertGreaterEqual(malformed, 1, "an unreadable line is counted, not dropped in silence")

    def test_a_new_install_line_has_no_current_version_and_is_still_read(self):
        rows, malformed = parse_plan_rows("Inst sl (5.02-1+b1 Debian:13.7/stable [arm64])\n")
        self.assertEqual(malformed, 0)
        self.assertEqual((rows[0].name, rows[0].candidate), ("sl", "5.02-1+b1"))


class SearchAndDetailParseTest(unittest.TestCase):
    def test_search_rows_split_on_the_first_separator_only(self):
        rows, malformed = parse_search_rows(fixture_text("search_rows.txt"))
        self.assertEqual(malformed, 0)
        kea = next(row for row in rows if row.name == "kea")
        self.assertEqual(kea.summary, "DHCP server [meta]")
        self.assertEqual((kea.state, kea.present, kea.kind), ("available", False, "available"))

    def test_a_summary_containing_the_separator_survives_whole(self):
        rows, _ = parse_search_rows("alsa-ucm-conf - Configuration files -- development files - more\n")
        self.assertEqual(rows[0].name, "alsa-ucm-conf")
        self.assertEqual(rows[0].summary, "Configuration files -- development files - more")

    def test_detail_stanzas_keep_every_documented_field_and_the_body_shape(self):
        records, malformed, dropped = parse_control_records(fixture_text("detail_curl.txt"))
        self.assertEqual((malformed, dropped), (0, 0))
        self.assertEqual(len(records), 2, "curl really has two versions in this box's lists")
        newest, older = records
        self.assertEqual(newest.version, "8.21.0-2~bpo13+1")
        self.assertEqual((newest.arch, newest.section, newest.priority), ("arm64", "web", "optional"))
        self.assertTrue(newest.depends, "Depends is a list, not a blob")
        self.assertLessEqual(len(newest.depends), MAX_DEPENDS)
        self.assertTrue(newest.homepage.startswith("https://"))
        self.assertTrue(newest.body, "the multi-line description is a body, not a guess")
        self.assertLessEqual(len(newest.body), MAX_LINES_PER_RECORD)
        self.assertLessEqual(newest.body_bytes, MAX_BYTES_PER_RECORD)
        self.assertNotEqual(newest.version, older.version)
        self.assertEqual(newest.summary, older.summary)

    def test_description_en_is_used_and_a_plain_description_is_preferred(self):
        records, _m, _d = parse_control_records(fixture_text("detail_markup.txt"))
        self.assertEqual(records[0].summary, "DHCP server [meta]")
        localised = parse_control_records("Package: x\nDescription-fr: français\n")[0]
        self.assertEqual(localised[0].summary, "français", "a localised field is still a description")
        both = parse_control_records("Package: x\nDescription-en: english\nDescription: plain\n")[0]
        self.assertEqual(both[0].summary, "plain", "the un-localised field wins")

    def test_a_glued_or_malformed_stanza_degrades_to_bounded_records(self):
        records, malformed, dropped = parse_control_records(fixture_text("control_invalid.txt"))
        self.assertTrue(records, "the readable part of a broken answer is still shown")
        self.assertGreater(malformed, 0, "and the unreadable part is counted")
        self.assertLessEqual(len(records), MAX_STANZAS)
        self.assertEqual(dropped, 0)
        for record in records:
            self.assertLessEqual(len(record.version), MAX_FIELD_CHARS)

    def test_the_stanza_bound_holds_against_a_hundred_versions(self):
        text = "".join(f"Package: many\nVersion: 1.{index}\nDescription: record {index}\n\n"
                       for index in range(100))
        records, _malformed, dropped = parse_control_records(text)
        self.assertEqual(len(records), MAX_STANZAS)
        self.assertEqual(dropped, 100 - MAX_STANZAS, "the drop is a number the UI can say out loud")

    def test_ranking_is_deterministic_and_prefix_first(self):
        rows = [PackageRow(name="zlib"), PackageRow(name="libbar"), PackageRow(name="libfoo")]
        ranked = rank_rows(rows, "lib")
        self.assertEqual([row.name for row in ranked], ["libbar", "libfoo", "zlib"])
        self.assertEqual([row.name for row in rank_rows(rows, "lib")], [row.name for row in ranked])

    def test_ranking_holds_for_a_row_with_no_name(self):
        self.assertEqual(len(rank_rows([PackageRow()], "lib")), 1)


class SanitisationTest(unittest.TestCase):
    def test_control_characters_and_escapes_never_survive_a_field(self):
        rows, _malformed = parse_dpkg_rows(fixture_text("installed_control_chars.txt"))
        self.assertTrue(rows)
        for row in rows:
            for value in (row.name, row.version, row.abbrev, row.arch, row.section, row.summary):
                self.assertEqual(value, strip_control(value), f"{value!r} still holds a control byte")
                self.assertNotIn("\x1b", value)
                self.assertLessEqual(len(value), MAX_FIELD_CHARS)
        self.assertTrue(any("red[31malert" in row.name for row in rows))

    def test_markup_looking_text_stays_data_for_the_renderer_to_escape(self):
        rows, _ = parse_dpkg_rows(fixture_text("installed_control_chars.txt"))
        marked = next(row for row in rows if "markup-package" in row.name)
        self.assertIn("[b]", marked.name, "the brackets are kept: the *view* escapes, not the parser")
        records, _m, _d = parse_control_records(fixture_text("detail_markup.txt"))
        self.assertIn("[meta]", records[0].summary)

    def test_invalid_utf8_is_replaced_not_raised(self):
        raw = fixture_bytes("installed_invalid_utf8.raw")
        with self.assertRaises(UnicodeDecodeError):
            raw.decode("utf-8")  # the fixture really is undecodable: that is what it is for
        rows, _malformed = parse_dpkg_rows(decode(raw))
        self.assertTrue(rows)
        for row in rows:
            row.name.encode("utf-8", "strict")  # no lone surrogates survive the repair
            row.version.encode("utf-8", "strict")

    def test_a_lone_continuation_byte_and_a_nul_do_not_become_records(self):
        rows, malformed = parse_dpkg_rows(b"a\xc2\n".decode("utf-8", "replace"))
        self.assertEqual((rows, malformed), ([], 1))
        rows, _ = parse_dpkg_rows(row_line("nul\x00name"))
        self.assertEqual(len(rows), 1, "a NUL inside a name is repaired, not fatal")

    def test_fields_are_bounded_even_when_the_tool_is_not(self):
        rows, _ = parse_dpkg_rows(fixture_text("installed_long_fields.txt"))
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertLessEqual(len(row.name), MAX_FIELD_CHARS)
            self.assertLessEqual(len(row.version), MAX_FIELD_CHARS)
            self.assertLessEqual(len(row.section), MAX_FIELD_CHARS)
        self.assertTrue(any(row.name.endswith("…") for row in rows), "a clipped field says so")

    def test_a_huge_record_set_stops_at_the_documented_bound(self):
        text = "".join(row_line(f"pkg-{index:06d}") for index in range(MAX_ROWS + 500))
        rows, malformed = parse_dpkg_rows(text)
        self.assertEqual((len(rows), malformed), (MAX_ROWS, 0))

    def test_a_huge_search_set_stops_at_the_same_bound(self):
        rows, _ = parse_search_rows(fixture_text("search_many_rows.txt"))
        self.assertLessEqual(len(rows), MAX_ROWS)
        self.assertGreater(len(rows), 1000, "the fixture is genuinely large, so the bound is real")

    def test_a_huge_description_body_is_bounded_in_lines_and_bytes(self):
        text = "Package: huge\nVersion: 1.0\nDescription: summary\n" + "".join(
            f" line {index} " + "x" * 200 + "\n" for index in range(600)
        )
        records, _malformed, _dropped = parse_control_records(text)
        record = records[0]
        self.assertLessEqual(len(record.body), MAX_LINES_PER_RECORD)
        self.assertLessEqual(record.body_bytes, MAX_BYTES_PER_RECORD)
        self.assertLessEqual(len(record.summary), MAX_SUMMARY_CHARS)
        self.assertGreater(record.body_lines, len(record.body), "and the UI can say how much was cut")

    def test_a_dependency_list_is_bounded_and_counted(self):
        depends = ", ".join(f"lib{index} (> 1)" for index in range(200))
        records, _m, _d = parse_control_records(f"Package: x\nVersion: 1\nDepends: {depends}\n\n")
        self.assertEqual(len(records[0].depends), MAX_DEPENDS)
        self.assertEqual(records[0].dropped, 200 - MAX_DEPENDS)

    def test_clip_and_message_are_total_functions(self):
        self.assertEqual(clip(""), "")
        self.assertEqual(clip("  padded  "), "padded")
        self.assertEqual(clip("u" * 5000, 10)[-1], "…")
        self.assertEqual(len(clip("u" * 5000, 10)), 10)
        self.assertEqual(message([]), "the command gave no explanation")
        self.assertEqual(message(["", "   "]), "the command gave no explanation")
        self.assertIn("E:", message(["E: first", "E: second", "E: third", "E: fourth"]))
        self.assertLessEqual(len(message(["x" * 400] * 6)), 300)
        self.assertEqual(clip("\x1b[31mred\x1b[0m"), "[31mred[0m")

    def test_split_lines_handles_every_line_ending(self):
        self.assertEqual(split_lines("a\r\nb\rc\nd"), ["a", "b", "c", "d"])
        self.assertEqual(split_lines(""), [])
        self.assertEqual(split_lines("\x00"), [])
        self.assertEqual(split_lines("a\x00b"), ["ab"])


class ArgvTest(unittest.TestCase):
    """§9: the service's whole external surface is argument vectors, built from constants."""

    def test_the_installed_query_vector_is_exact(self):
        self.assertEqual(
            dpkg_show_argv(AptTools(), installed_patterns(0)),
            (
                "dpkg-query",
                "--no-pager",
                "--show",
                "--showformat=" + FIELD_SEP.join(SHOW_FIELDS) + "\\n",
                "[a-c]*",
            ),
        )
        self.assertIn("--no-pager", dpkg_show_argv(AptTools(), ("x",)),
                      "dpkg-query(1) warns that a pager runs through `$SHELL -c`; the flag forecloses it")

    def test_the_plan_query_is_the_documented_no_action_pair(self):
        vector = plan_argv(AptTools())
        self.assertEqual(vector, ("apt-get", "--no-color", "--quiet", "--quiet", "--simulate", "upgrade"))
        self.assertIn("--simulate", vector,
                      "quiet level 2 implies -y, so --simulate is the pairing apt-get(8) demands")
        self.assertNotIn("-y", vector)
        self.assertNotIn("--assume-yes", vector)

    def test_the_search_vector_carries_only_a_literal_pattern(self):
        vector = search_argv(AptTools(), "libstdc++6")
        self.assertEqual(vector, ("apt-cache", "search", "--names-only", literal_pattern("libstdc++6")))
        self.assertTrue(vector[-1].startswith("["), "a pattern that can never look like an option")
        self.assertEqual(vector[-1], "[l][i][b][s][t][d][c][+][+][6]")

    def test_the_detail_vectors_name_one_validated_package(self):
        self.assertEqual(detail_argv(AptTools(), "bash"), ("apt-cache", "show", "bash"))
        self.assertEqual(dpkg_show_argv(AptTools(), ("bash",))[-1], "bash")
        for bad in ("bash; rm -rf /", "-oDir::State=/tmp", "$(id)", "`id`"):
            with self.subTest(name=bad), self.assertRaises(ValueError):
                detail_argv(AptTools(), bad)

    def test_no_vector_anywhere_is_a_shell_or_an_elevation(self):
        vectors = [
            dpkg_show_argv(AptTools(), installed_patterns(2)),
            dpkg_show_argv(AptTools(), installed_patterns(0, "bash")),
            plan_argv(AptTools()),
            search_argv(AptTools(), "curl"),
            detail_argv(AptTools(), "curl"),
            *[action_argv(action, "curl") for action in ("install", "upgrade", "remove")],
        ]
        for vector in vectors:
            self.assertTrue(vector and all(isinstance(part, str) for part in vector))
            self.assertLessEqual(len(vector), 8)
            for forbidden in ("sh", "bash", "zsh", "dash", "-c", "sudo", "su", "pkexec"):
                self.assertNotIn(forbidden, vector, f"{vector} would cross §9")
            self.assertFalse(any(part.startswith("-c") for part in vector))
            self.assertFalse(any(";" in part or "|" in part or "$(" in part for part in vector))

    def test_the_pages_are_documented_and_wrap(self):
        self.assertEqual(len(PAGES), PAGE_COUNT)
        self.assertEqual(installed_patterns(0), ("[a-c]*",))
        self.assertEqual(installed_patterns(PAGE_COUNT - 1), ("[^a-z0-9]*",))
        self.assertEqual(installed_patterns(PAGE_COUNT), installed_patterns(0), "a page wraps, never escapes")
        self.assertEqual(installed_label(0), "a–c")

    def test_a_filter_cannot_start_with_a_dash(self):
        self.assertEqual(installed_patterns(0, "bash"), ("*bash*",))
        self.assertEqual(installed_patterns(0, "-oDir::State=/tmp"), ("*-oDir::State=/tmp*",))
        for term in ("-x", "-", "-x*", "--assume-yes"):
            pattern = installed_patterns(0, term)[0]
            self.assertTrue(pattern.startswith("*"), f"{term!r} became {pattern!r}, which dpkg would read as a flag")
            self.assertFalse(pattern.startswith("-"), term)

    def test_a_term_that_is_not_package_text_is_refused_by_the_grammar(self):
        for term in ("a", "x" * 65, "bash; rm", "a b", "é", "", "*.deb", "\x1bbash", "$(id)", "a|b"):
            with self.subTest(term=term):
                self.assertIsNone(
                    SEARCH_TERM.match(term),
                    f"{term!r} must not be accepted as a search or filter term",
                )
        self.assertIsNotNone(SEARCH_TERM.match("libstdc++6"))

    def test_a_term_that_is_legal_cannot_reach_a_tool_as_an_option(self):
        # `-y` is package-name text, so the grammar admits it: what stops it being an option is the
        # *shape* every argv builder gives it — a wrapped glob, a bracketed regex, never a bare token.
        self.assertIsNotNone(SEARCH_TERM.match("-y"))
        self.assertEqual(installed_patterns(1, "-y"), ("*-y*",))
        self.assertEqual(search_argv(AptTools(), "-y")[-1], "[-][y]")
        self.assertTrue(literal_pattern("-y").startswith("["))
        self.assertTrue(installed_patterns(1, "-y")[0].startswith("*"))


class NameValidationTest(unittest.TestCase):
    def test_the_grammar_admits_real_debian_names(self):
        for name in ("bash", "libstdc++6", "gcc-12-base", "python3.13", "x11-utils",
                     "aic8800-usb-dkms", "1password", "dpkg", "libnspr4", "fontconfig-config"):
            with self.subTest(name=name):
                self.assertEqual(require_name(name), name)

    def test_it_rejects_everything_that_could_change_what_a_command_means(self):
        hostile = (
            "", " ", "x", "-y", "--assume-yes", "-oAPT::Color=false", "curl=8.0", "curl/stable",
            "curl -y", "curl; rm -rf /", "curl && echo pwned", "curl | sh", "$(id)", "`id`",
            "curl\nrm", "curl\r\nrm", "\x1b[31mcurl", "curl*", "curl?", "[c]url", "ä", "a" * 200,
            "/bin/curl", "./curl", "../etc/shadow",
        )
        for name in hostile:
            with self.subTest(name=name[:24]):
                with self.assertRaises(ValueError) as caught:
                    require_name(name)
                self.assertIn("is not a package name", str(caught.exception))

    def test_a_refusal_quotes_the_rejected_name_back_safely(self):
        try:
            require_name("curl\x1b[31m; rm -rf /")
        except ValueError as error:
            text = str(error)
            self.assertEqual(text, strip_control(text))
            self.assertLessEqual(len(text), 300)
        else:  # pragma: no cover - the name above must be refused
            self.fail("an escape sequence was accepted as part of a package name")


class ActionCompositionTest(unittest.TestCase):
    def test_the_three_actions_have_exact_vectors_and_commands(self):
        self.assertEqual(action_argv("install", "curl"), ("apt", "install", "curl"))
        self.assertEqual(action_argv("upgrade", "curl"), ("apt", "upgrade", "curl"))
        self.assertEqual(action_argv("remove", "curl"), ("apt", "remove", "curl"))
        self.assertEqual(action_command("install", "curl"), "sudo apt install curl")
        self.assertEqual(action_command("upgrade", "curl"), "sudo apt upgrade curl")
        self.assertEqual(action_command("remove", "curl"), "sudo apt remove curl")
        with self.assertRaises(ValueError):
            action_argv("install-all", "curl")

    def test_the_dialog_names_the_action_and_the_package(self):
        install = action_plan("install", "curl")
        upgrade = action_plan("upgrade", "curl", PackageRow(name="curl", version="8.1", candidate="8.2"))
        remove = action_plan("remove", "curl")
        self.assertEqual(
            (install.title, upgrade.title, remove.title),
            ("Install curl?", "Upgrade curl?", "Remove curl?"),
        )
        self.assertIn("8.1", upgrade.question)
        self.assertIn("8.2", upgrade.question, "the upgrade dialog says what would move to what")
        self.assertNotEqual(install.question, remove.question, "install and removal are not one question")
        self.assertIn("never elevates", install.question)
        for plan in (install, upgrade, remove):
            self.assertIn(plan.command, plan.question, "the command is shown before it is attempted")
            self.assertNotIn("sudo", plan.argv, "the elevated text is never argv (§9)")

    def test_a_name_that_came_from_apt_cannot_become_an_argument(self):
        for hostile in ("curl -y", "curl;reboot", "--simulate", "a b"):
            row = PackageRow(name=hostile)
            with self.subTest(name=hostile), self.assertRaises(ValueError):
                action_plan("install", row.name, row)

    def test_the_may_attempt_rule_refuses_to_run_as_root(self):
        self.assertFalse(may_attempt(0), "§9: no package operation as root, ever")
        self.assertTrue(may_attempt(1000))

    def test_a_refusal_is_reported_as_the_exact_command(self):
        plan = action_plan("install", "curl")
        refusal = ActionRun(
            exit_code=100,
            summary="exit 100, 0.0s",
            error="Error: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), are you root?",
        )
        report = action_outcome(plan, refusal)
        self.assertEqual(report.tone, "warning")
        self.assertIn("sudo apt install curl", report.body)
        self.assertTrue(report.needs_root, "apt's own words said why")
        self.assertNotIn("sudo", plan.argv)

    def test_every_outcome_branch_carries_the_command(self):
        plan = action_plan("remove", "curl")
        for run in (
            ActionRun(attempted=False),
            ActionRun(spawn_failed=True, error="apt: command not found"),
            ActionRun(settled=False, seconds=10.0),
            ActionRun(exit_code=0),
            ActionRun(exit_code=100, summary="exit 100, 0.1s"),
        ):
            with self.subTest(attempted=run.attempted, code=run.exit_code):
                report = action_outcome(plan, run)
                self.assertIn("sudo apt remove curl", report.body, "never a silent swallow (§5)")
                self.assertIn(report.tone, ("info", "warning", "error"))
                self.assertEqual(report.command, plan.command)

    def test_an_unsettled_attempt_is_reported_as_stopped(self):
        report = action_outcome(action_plan("install", "curl"), ActionRun(settled=False, seconds=10.0))
        self.assertIn("was stopped", report.body)


class QueryThroughTheCapturePathTest(ServiceHarness):
    """The service's own decisions — empty, failed, capped, absent, timeout — against a recording door."""

    async def test_installed_page_returns_bounded_rows_and_the_truth_about_size(self):
        service, launcher = make_service([(0, fixture_text("installed_range.txt"), "")])
        result = await service.installed(0)
        self.assertEqual(result.state, "ok")
        self.assertEqual((result.total, result.held), (139, 139))
        self.assertEqual((result.skipped, len(result.rows)), (93, 46))
        self.assertTrue(all(row.present for row in result.rows))
        self.assertEqual(launcher.vectors, [dpkg_show_argv(AptTools(), installed_patterns(0))])
        self.assertEqual(launcher.forgotten, [1], "the capture leaves the launcher's table (§8)")
        self.assertGreater(result.duration_ms, 0.0)

    async def test_a_page_larger_than_the_window_is_reported_as_capped(self):
        text = "".join(row_line(f"pkg-{index:06d}") for index in range(1200))
        service, launcher = make_service([(0, text, "")])
        result = await service.installed(3)
        self.assertEqual(result.state, "capped")
        self.assertEqual(result.held, OUTPUT_LINES, "the window the launcher keeps is the bound")
        self.assertEqual(result.total, 1200, "and the count the command printed is still told")
        self.assertEqual(result.dropped, 700)
        self.assertEqual(len(result.rows), OUTPUT_LINES)
        self.assertEqual(launcher.forgotten, [1])

    async def test_a_nonzero_exit_with_rows_is_a_failure_not_a_short_list(self):
        service, _launcher = make_service([(1, fixture_text("installed_range.txt"), "")])
        result = await service.installed(0)
        self.assertEqual(result.state, "failed")
        self.assertEqual(result.rows, (), "a failed answer is not a short one (§6)")
        self.assertFalse(result.usable)

    async def test_dpkg_querys_documented_exit_one_with_nothing_parsed_is_empty(self):
        service, _launcher = make_service([(1, "", fixture_text("dpkg_no_match.err"))])
        result = await service.installed(9)
        self.assertEqual(result.state, "empty")
        self.assertEqual(result.error, "", "an empty page is an answer, not an alarm")

    async def test_a_fatal_query_error_is_said_in_apt_words(self):
        service, _launcher = make_service(
            [(2, "", "E: unable to open the dpkg database - Permission denied (13)")]
        )
        result = await service.installed(0)
        self.assertEqual(result.state, "failed")
        self.assertIn("dpkg database", result.error)

    async def test_the_upgrade_plan_distinguishes_empty_from_a_broken_cache(self):
        service, launcher = make_service([(0, fixture_text("upgradable_none.txt"), "")])
        result = await service.upgradable()
        self.assertEqual(result.state, "empty")
        self.assertEqual(launcher.vectors, [plan_argv(AptTools())])

        service, _launcher = make_service(
            [(100, fixture_text("plan_solver_error.txt"), fixture_text("plan_solver_error.err"))]
        )
        broken = await service.upgradable()
        self.assertEqual(broken.state, "failed")
        self.assertIn("exited 100", broken.error)
        self.assertIn("Unable to correct problems", broken.error)

    async def test_a_real_upgrade_plan_survives_as_a_row(self):
        service, _launcher = make_service([(0, fixture_text("upgradable_plan.txt"), "")])
        result = await service.upgradable()
        self.assertEqual(result.state, "ok")
        self.assertEqual(len(result.rows), 1)
        self.assertEqual(result.rows[0].candidate, "2.62.0-2~bpo13+1")
        self.assertEqual(result.rows[0].origin, "Debian Backports:stable-backports [all]")

    async def test_removal_lines_are_counted_as_skipped_not_as_upgrades(self):
        service, _launcher = make_service([(0, fixture_text("plan_with_removals.txt"), "")])
        result = await service.upgradable()
        self.assertEqual(len(result.rows), 1, "only the Inst line with a bracket is an upgrade")
        self.assertEqual(result.skipped, 25, "the Remv half of the plan is said, not swallowed")

    async def test_search_reports_empty_for_a_term_that_matches_nothing(self):
        service, launcher = make_service([(0, "", "")])
        result = await service.search("zzznope")
        self.assertEqual(result.state, "empty")
        self.assertEqual(launcher.vectors, [search_argv(AptTools(), "zzznope")])

    async def test_search_rejects_a_term_before_reaching_the_launcher(self):
        service, launcher = make_service([(0, fixture_text("search_rows.txt"), "")])
        for term in ("a", "x" * 65, "-oDir::State=/tmp", "bash; rm"):
            with self.subTest(term=term):
                result = await service.search(term)
                self.assertEqual(result.state, "failed")
                self.assertIn("cannot be searched", result.error)
        self.assertEqual(launcher.vectors, [], "a rejected term never becomes an argv (§9)")

    async def test_detail_runs_two_queries_and_reports_both(self):
        service, launcher = make_service(
            [(0, fixture_text("detail_curl.txt"), ""),
             (0, row_line("curl", "8.14.1-2+deb13u5", "ii ", "arm64", "web"), "")]
        )
        detail = await service.detail("curl")
        self.assertEqual(detail.state, "ok")
        self.assertEqual(len(detail.records), 2)
        self.assertEqual(detail.installed.version, "8.14.1-2+deb13u5")
        self.assertEqual(
            launcher.vectors,
            [("apt-cache", "show", "curl"), dpkg_show_argv(AptTools(), ("curl",))],
        )
        self.assertEqual(detail.argvs, tuple(launcher.vectors))
        self.assertEqual(launcher.forgotten, [1, 2], "two captures, both released (§8)")

    async def test_an_uninstalled_package_says_so_instead_of_inventing_a_version(self):
        service, _launcher = make_service(
            [(0, fixture_text("detail_markup.txt"), ""),
             (1, "", "dpkg-query: no packages found matching kea")]
        )
        detail = await service.detail("kea")
        self.assertEqual(detail.state, "ok")
        self.assertIsNone(detail.installed, "dpkg's documented exit 1 is 'not on the system'")
        self.assertEqual(detail.notes, (), "and that is not a failure to report")

    async def test_a_broken_dpkg_database_is_said_in_the_notes(self):
        service, _launcher = make_service(
            [(0, fixture_text("detail_curl.txt"), ""),
             (2, "", "E: unable to read the status database")]
        )
        detail = await service.detail("curl")
        self.assertTrue(any("installed state query failed" in note for note in detail.notes), detail.notes)

    async def test_a_name_apt_does_not_know_is_an_empty_answer_with_apts_words(self):
        service, _launcher = make_service([(100, "", fixture_text("detail_missing.err")), (1, "", "")])
        detail = await service.detail("zzz-not-a-package")
        self.assertEqual(detail.state, "empty")
        self.assertIn("No packages found", detail.error)

    async def test_a_bad_name_is_refused_without_a_spawn(self):
        service, launcher = make_service([(0, "", "")])
        detail = await service.detail("curl -y")
        self.assertEqual(detail.state, "failed")
        self.assertIn("is not a package name", detail.error)
        self.assertEqual(launcher.vectors, [])

    async def test_a_spawn_that_never_started_is_an_unavailable_state(self):
        service, _launcher = make_service([(0, "", "")], spawn_error="apt-cache: command not found")
        result = await service.search("bash")
        self.assertEqual(result.state, "absent")
        self.assertIn("command not found", result.error)
        self.assertEqual(result.rows, ())

    async def test_a_query_that_overruns_its_budget_is_stopped_not_watched(self):
        service, launcher = make_service([(0, "", "")], hang=True, seconds=0.05)
        result = await service.installed(0)
        self.assertEqual(result.state, "timeout")
        self.assertEqual(launcher.stopped, [dpkg_show_argv(AptTools(), installed_patterns(0))])
        self.assertLess(result.duration_ms, QUERY_SECONDS * 1000.0)

    async def test_a_missing_tool_never_reaches_the_launcher(self):
        missing = AptTools(dpkg_query=("/nonexistent/dpkg-query",),
                           apt_cache=("/nonexistent/apt-cache",),
                           apt_get=("apt-get",))
        service, launcher = make_service([(0, "", "")], tools=missing)
        self.assertEqual(service.missing_tools(), ("dpkg-query", "apt-cache"))
        result = await service.installed(0)
        self.assertEqual(result.state, "absent")
        self.assertIn("dpkg-query", result.error)
        self.assertEqual(launcher.vectors, [], "a machine without apt is a state, not a crash (§6)")

    async def test_the_service_holds_the_last_answer_per_label_for_a_repaint(self):
        service, launcher = make_service([(0, fixture_text("search_rows.txt"), "")] * 3)
        first = await service.search("kea")
        self.assertIs(service.cached("search:kea"), first, "a resize repaints from data, not from apt")
        second = await service.search("kea")
        self.assertEqual(len(launcher.vectors), 2, "an explicit query still goes to the tool (§8)")
        self.assertEqual(first.rows, second.rows)
        service.forget_cache()
        self.assertIsNone(service.cached("search:kea"))

    async def test_the_action_attempt_hands_the_launcher_exactly_the_non_elevated_argv(self):
        service, launcher = make_service([(100, "", fixture_text("action_refusal.err"))])
        plan = action_plan("install", "curl")
        run = await service.attempt(plan)
        self.assertEqual(launcher.vectors, [("apt", "install", "curl")])
        self.assertEqual(run.exit_code, 100)
        self.assertTrue(run.settled)
        self.assertFalse(run.changed_anything, "an attempt is not a transaction (§9)")
        report = action_outcome(plan, run)
        self.assertIn("sudo apt install curl", report.body)
        self.assertTrue(report.needs_root, "apt's own words say why, and the user hears them")
        self.assertNotIn("sudo apt install curl", launcher.vectors, "the elevated text is never argv")

    async def test_an_attempt_that_overruns_is_stopped_and_still_prints_the_command(self):
        service, launcher = make_service([(0, "", "")], hang=True, seconds=0.05)
        plan = action_plan("remove", "curl")
        run = await service.attempt(plan)
        self.assertFalse(run.settled)
        self.assertEqual(launcher.stopped, [("apt", "remove", "curl")])
        self.assertIn("sudo apt remove curl", action_outcome(plan, run).body)

    async def test_a_root_desktop_is_refused_before_anything_is_launched(self):
        service, launcher = make_service([(0, "", "")])
        run = await service.attempt(action_plan("install", "curl"), euid=0)
        self.assertFalse(run.attempted)
        self.assertEqual(launcher.vectors, [], "no argv, no child, no transaction (§9)")

    async def test_a_transaction_argv_never_contains_the_assume_yes_option(self):
        service, launcher = make_service([(100, "", "")] * 3)
        for action in ("install", "upgrade", "remove"):
            await service.attempt(action_plan(action, "curl"))
        self.assertEqual(launcher.vectors, [action_argv(a, "curl") for a in ("install", "upgrade", "remove")])
        for vector in launcher.vectors:
            self.assertNotIn("-y", vector)
            self.assertNotIn("--assume-yes", vector)
            self.assertNotIn("sudo", vector)
            self.assertEqual(len(vector), 3, "verb plus one validated name, nothing else (§9)")


class RealLauncherDegradeTest(ServiceHarness):
    """The double is not allowed to be nicer than the door: these use the real `LauncherService`."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.launcher = LauncherService(self.owner, LauncherSettings())
        self.addAsyncCleanup(self.launcher.shutdown)

    async def test_a_program_that_cannot_be_spawned_degrades_instead_of_raising(self):
        service = AptService(self.launcher)
        captured = await service._capture(("/nonexistent/dpkg-query", "--show"), "probe", 5.0)
        self.assertIs(captured.state, ProcessState.FAILED)
        self.assertIn("command not found", captured.error)
        self.assertEqual(self.launcher.running, ())

    async def test_a_query_whose_tool_is_absent_reports_absent(self):
        service = AptService(
            self.launcher,
            AptTools(dpkg_query=("/nonexistent/dpkg-query",), apt_cache=("apt-cache",),
                     apt_get=("apt-get",), apt=("apt",)),
        )
        result = await service.installed(0)
        self.assertEqual(result.state, "absent")
        self.assertIn("dpkg-query", result.error)
        self.assertEqual(self.launcher.launches, (), "nothing was even tried (§6)")

    async def test_a_child_that_prints_a_fixture_through_the_real_path_parses(self):
        text = fixture_text("installed_range.txt").rstrip("\n")
        tools = AptTools(dpkg_query=tuple(python_command("import sys\nprint(sys.argv[1])", text)))
        service = AptService(self.launcher, tools)
        result = await service.installed(0)
        self.assertEqual(result.state, "ok")
        self.assertEqual((len(result.rows), result.skipped), (46, 93),
                         "the real door sanitises lines; the printable separator is what survives it")
        self.assertEqual(self.launcher.launches, (), "every query is forgotten when it is done (§8)")

    async def test_a_real_child_that_fails_is_reported_not_raised(self):
        tools = AptTools(apt_get=tuple(python_command("import sys; sys.exit(100)")))
        service = AptService(self.launcher, tools)
        result = await service.upgradable()
        self.assertEqual(result.state, "failed")
        self.assertIn("100", result.error)
        self.assertEqual(self.launcher.running, ())

    async def test_a_real_child_that_never_ends_is_stopped(self):
        tools = AptTools(
            apt_get=tuple(python_command("import time\nprint('x')\ntime.sleep(30)\n"))
        )
        service = AptService(self.launcher, tools, plan_seconds=0.2)
        result = await service.upgradable()
        self.assertEqual(result.state, "timeout")
        settled = await wait_no_running(self.launcher)
        self.assertTrue(settled, "no apt child outlives the query that stopped it (§7)")


async def wait_no_running(launcher: LauncherService, seconds: float = 3.0) -> bool:
    deadline = asyncio.get_running_loop().time() + seconds
    while asyncio.get_running_loop().time() < deadline:
        if not launcher.running:
            return True
        await asyncio.sleep(0.02)
    return not launcher.running


if __name__ == "__main__":  # pragma: no cover - unittest drives the suite
    unittest.main()
