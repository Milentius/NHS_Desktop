"""BM1 service tests: marker grammar, findings, planner, preview, backups, atomic write.

The whole suite runs against throwaway temp files and a sandboxed `$HOME`/XDG root
(`tests.helpers.XDGTestCase`) — the real `~/.bashrc` is never read or written by any test
here (BM1 non-goal 5), and nothing sources or executes the fixture text: these are string
and filesystem facts only. `bash -n` execution is the view's job and is proven in
`tests/test_bashrcview.py`; this file never spawns.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from nhsd.services import bashrc
from tests.helpers import XDGTestCase


def make_block(block_id: str, body_lines) -> str:
    """A nhsd-shaped MANAGED block as file text (header, body, footer, trailing newline)."""
    return "\n".join(bashrc.block_lines(block_id, list(body_lines))) + "\n"


class GrammarRoundTripTest(unittest.TestCase):
    """The shipped grammar: what we write, we can read back, and re-applying changes nothing."""

    def test_header_carries_the_agent_and_hash(self):
        block = bashrc.render_block("prompt", bashrc.PRESETS[0])
        head = block[0]
        self.assertTrue(head.startswith("# BEGIN NHSD MANAGED (nhsd:bashrc:prompt; managed-by=nhsd; sha256="))
        self.assertEqual(len(head), len("# BEGIN NHSD MANAGED (nhsd:bashrc:prompt; managed-by=nhsd; sha256=") + 64 + 1)
        self.assertEqual(block[-1], "# END NHSD MANAGED (nhsd:bashrc:prompt)")
        # greppable, exactly once, as the brief's grammar spells it:
        self.assertIn("nhsd:bashrc:", head)
        parsed = bashrc.parse_file("\n".join(block) + "\n")
        self.assertEqual(parsed.findings, ())
        self.assertTrue(parsed.block("prompt").intact)

    def test_apply_is_intact_and_idempotent(self):
        plan = bashrc.plan_apply("# user file\n", "plain")
        self.assertTrue(plan.ok)
        self.assertEqual(plan.action, "append")
        again = bashrc.plan_apply(plan.candidate, "plain")
        self.assertTrue(again.ok)
        self.assertEqual(again.action, "noop")
        self.assertEqual(again.candidate, plan.candidate)  # byte-identical re-apply

    def test_hash_tracks_content(self):
        bodies = {"a": ["PS1='x'"], "b": ["PS1='y'"]}
        self.assertNotEqual(bashrc.compute_hash(bodies["a"]), bashrc.compute_hash(bodies["b"]))
        headers = [bashrc.render_block("prompt", preset)[0] for preset in bashrc.PRESETS]
        self.assertEqual(len(set(headers)), len(bashrc.PRESETS), "each preset hashes its own body")

    def test_generated_content_is_static_escaping_only(self):
        for preset in bashrc.PRESETS:
            generated = "\n".join(bashrc.render_block("prompt", preset))
            self.assertNotIn("$(", generated, "no command substitution anywhere we generate")
            self.assertNotIn("`", generated, "no backticks anywhere we generate")
            self.assertEqual(generated.count("PS1="), 1, "one assignment per block")
            self.assertIn("PS1='", generated)
            self.assertNotIn("'", preset.template, "single-quote-safe templates")

    def test_block_appended_at_end_over_debian_default(self):
        debian = '# some default PS1\nPS1="\\u@\\h:\\w\\$ "\nalias ll="ls -l"\n'
        plan = bashrc.plan_apply(debian, "color")
        self.assertTrue(plan.ok)
        self.assertIn("PS1=", plan.candidate[plan.candidate.index("# BEGIN NHSD MANAGED") :])
        self.assertTrue(plan.candidate.endswith("# END NHSD MANAGED (nhsd:bashrc:prompt)\n"))
        self.assertIn('PS1="\\u@\\h:\\w\\$ "', plan.candidate)  # the user's line stands untouched

    def test_append_survives_missing_trailing_newline(self):
        plan = bashrc.plan_apply("last user line", "userhost")
        self.assertTrue(plan.ok)
        self.assertTrue(plan.candidate.startswith("last user line\n"))
        self.assertTrue(plan.candidate.endswith("\n"))


class FindingsMatrixTest(unittest.TestCase):
    """Every anomaly is a NAMED finding, report-only. Nothing is ever auto-fixed or deleted."""

    def kinds(self, text: str):
        return {finding.kind for finding in bashrc.parse_file(text).findings}

    def test_clean_file_has_no_findings(self):
        parsed = bashrc.parse_file("# just comments\nexport PATH=/x\n")
        self.assertEqual(parsed.findings, ())
        self.assertFalse(parsed.blocked)

    def test_unclosed_begin(self):
        parsed = bashrc.parse_file("# BEGIN NHSD MANAGED (nhsd:bashrc:prompt; managed-by=nhsd; sha256="
                                   + "0" * 64 + ")\nPS1='x'\n")
        self.assertIn(bashrc.UNCLOSED_BEGIN, [f.kind for f in parsed.findings])
        self.assertTrue(parsed.blocked)

    def test_orphan_end(self):
        text = "a\n# END NHSD MANAGED (nhsd:bashrc:prompt)\n"
        parsed = bashrc.parse_file(text)
        self.assertIn(bashrc.ORPHAN_END, self.kinds(text))
        self.assertTrue(parsed.blocked)

    def test_mismatched_end_abandons_the_region(self):
        text = ("# BEGIN NHSD MANAGED (nhsd:bashrc:one; managed-by=nhsd; sha256=" + "0" * 64 + ")\n"
                "x\n# END NHSD MANAGED (nhsd:bashrc:two)\n")
        parsed = bashrc.parse_file(text)
        self.assertIn(bashrc.MISMATCHED_END, self.kinds(text))
        self.assertIsNone(parsed.block("one"))  # which line closes it is no longer a fact we can state
        self.assertTrue(parsed.blocked)

    def test_nested_begin_is_a_finding_and_content(self):
        block = bashrc.render_block("prompt", bashrc.PRESETS[0])
        text = "\n".join([block[0], block[0], "PS1='x'", block[-1]]) + "\n"
        parsed = bashrc.parse_file(text)
        self.assertIn(bashrc.NESTED_BEGIN, self.kinds(text))
        self.assertIn(bashrc.EDITED_BY_USER, self.kinds(text))  # the inner BEGIN rides the hash
        self.assertTrue(parsed.blocked)

    def test_duplicate_id_marks_both_ambiguous_and_refuses(self):
        block = bashrc.render_block("prompt", bashrc.PRESETS[0])
        text = "\n".join(block) + "\n" + "\n".join(block) + "\n"
        parsed = bashrc.parse_file(text)
        self.assertIn(bashrc.DUPLICATE_ID, self.kinds(text))
        self.assertTrue(parsed.block("prompt").ambiguous)
        refusal = bashrc.plan_apply(text, "plain")
        self.assertFalse(refusal.ok)
        self.assertEqual(refusal.reason, bashrc.REASON_BLOCKED_FILE)
        removal = bashrc.plan_remove(text)
        self.assertFalse(removal.ok)
        self.assertEqual(removal.reason, bashrc.REASON_BLOCKED_FILE)

    def test_takeover_blocks_are_listed_read_only(self):
        text = ("a\n# BEGIN NHSD TAKEOVER (keepme)\nexport Z=1\n# END NHSD TAKEOVER (keepme)\nb\n")
        parsed = bashrc.parse_file(text)
        self.assertIn(bashrc.TAKEOVER_FOUND, self.kinds(text))
        self.assertEqual(len(parsed.takeover), 1)
        self.assertEqual(parsed.takeover[0].block_id, "keepme")
        self.assertFalse(parsed.blocked)  # a takeover never blocks: we never touch it
        plan = bashrc.plan_apply(text, "plain")
        self.assertTrue(plan.ok)  # appending OUR managed block is still safe
        self.assertIn("# BEGIN NHSD TAKEOVER (keepme)", plan.candidate)  # untouched
        removal = bashrc.plan_remove(text, "keepme")  # takeover ids are not managed blocks
        self.assertFalse(removal.ok)
        self.assertEqual(removal.reason, bashrc.REASON_ABSENT)

    def test_takeover_open_to_eof_is_unclosed(self):
        text = "# BEGIN NHSD TAKEOVER (half)\ncontent\n"
        parsed = bashrc.parse_file(text)
        self.assertIn(bashrc.UNCLOSED_BEGIN, self.kinds(text))
        self.assertTrue(parsed.blocked)

    def test_wrong_kind_wrapping_is_a_warning_not_an_undo(self):
        # The user wrapped THEIR lines in MANAGED markers (no nhsd header): a named finding,
        # the block is theirs forever — refuse to overwrite, refuse to remove, keep the lines.
        text = make_block("mine", ["echo mine"])
        text = "# BEGIN NHSD MANAGED (nhsd:bashrc:mine)\necho mine\n# END NHSD MANAGED (nhsd:bashrc:mine)\n"
        parsed = bashrc.parse_file(text)
        self.assertIn(bashrc.HAND_AUTHORED, self.kinds(text))
        self.assertFalse(parsed.block("mine").intact)
        same = bashrc.plan_apply(text, "plain", block_id="mine")
        self.assertFalse(same.ok)
        self.assertEqual(same.reason, bashrc.REASON_HAND_AUTHORED)
        away = bashrc.plan_apply(text, "plain")  # OUR id is distinct: append proceeds
        self.assertTrue(away.ok)
        self.assertIn("echo mine", away.candidate)
        self.assertEqual(bashrc.plan_remove(text, "mine").reason, bashrc.REASON_HAND_AUTHORED)

    def test_edited_by_user_refuses_overwrite_and_removal(self):
        text = make_block("prompt", ["PS1='original'"])
        tampered = text.replace("PS1='original'", "PS1='original'  # user tweak")
        parsed = bashrc.parse_file(tampered)
        self.assertIn(bashrc.EDITED_BY_USER, self.kinds(tampered))
        apply = bashrc.plan_apply(tampered, "plain")
        self.assertFalse(apply.ok)
        self.assertEqual(apply.reason, bashrc.REASON_EDITED)
        removal = bashrc.plan_remove(tampered)
        self.assertFalse(removal.ok)
        self.assertEqual(removal.reason, bashrc.REASON_EDITED)
        self.assertEqual(bashrc.plan_status(tampered), "edited")

    def test_foreign_agent_header_is_not_ours(self):
        body = ["PS1='foreign'"]
        foreign = (
            "# BEGIN NHSD MANAGED (nhsd:bashrc:prompt; managed-by=othership; sha256="
            + bashrc.compute_hash(body) + ")\n" + "\n".join(body) + "\n"
            + "# END NHSD MANAGED (nhsd:bashrc:prompt)\n"
        )
        parsed = bashrc.parse_file(foreign)
        self.assertIn(bashrc.HAND_AUTHORED, self.kinds(foreign))
        self.assertFalse(parsed.block("prompt").intact)
        self.assertEqual(bashrc.plan_status(foreign), "hand-authored")
        self.assertFalse(bashrc.plan_apply(foreign, "plain").ok)

    def test_near_miss_markers_are_plain_text(self):
        text = ("# begin nhsd managed (nhsd:bashrc:prompt)\n"
                "# BEGIN NHSD MANAGED (nhsd:bashrc:prompt)  \n"   # trailing spaces: user text
                "# BEGIN NHSD MANAGED (nhsd:bashrc:prompt); extra\n")
        self.assertEqual(bashrc.parse_file(text).findings, ())
        self.assertEqual(bashrc.plan_status(text), "absent")


class PlannerTest(unittest.TestCase):
    """The planner builds candidate TEXT in memory; nothing reaches disk from here."""

    def seed(self):
        return "# head\nPS1=\"default\"\n# tail\n"

    def test_replace_only_touches_the_block(self):
        applied = bashrc.plan_apply(self.seed(), "plain").candidate
        changed = bashrc.plan_apply(applied, "twoline")
        self.assertTrue(changed.ok)
        self.assertEqual(changed.action, "replace")
        for line in ("# head", 'PS1="default"', "# tail"):
            self.assertIn(line, changed.candidate.splitlines())
        self.assertEqual(changed.candidate.count("# BEGIN NHSD MANAGED"), 1)
        self.assertEqual(bashrc.plan_status(changed.candidate), "intact")

    def test_replace_keeps_the_file_including_the_block_byte_shape(self):
        applied = bashrc.plan_apply(self.seed(), "plain").candidate
        self.assertEqual(bashrc.plan_apply(applied, "plain").action, "noop")
        swapped = bashrc.plan_apply(applied, "slim").candidate
        self.assertTrue(swapped.startswith(self.seed()))
        self.assertIn(bashrc.PRESETS[4].template, swapped)

    def test_blocked_file_refuses_append_and_names_findings(self):
        text = "# BEGIN NHSD MANAGED (nhsd:bashrc:other)\ndangling\n"
        refusal = bashrc.plan_apply(text, "plain")
        self.assertFalse(refusal.ok)
        self.assertEqual(refusal.reason, bashrc.REASON_BLOCKED_FILE)
        self.assertTrue(any(f.kind == bashrc.UNCLOSED_BEGIN for f in refusal.findings))

    def test_unknown_preset_refused(self):
        self.assertEqual(bashrc.plan_apply(self.seed(), "nope").reason, bashrc.REASON_UNKNOWN_PRESET)

    def test_missing_file_creates_only_our_block(self):
        plan = bashrc.plan_apply(None, "color")
        self.assertTrue(plan.ok)
        self.assertEqual(plan.action, "create")
        self.assertEqual(plan.snapshot, bashrc.MISSING_SNAPSHOT)
        self.assertEqual(bashrc.plan_status(None), "absent")
        self.assertTrue(plan.candidate.startswith("# BEGIN NHSD MANAGED"))
        self.assertNotIn("PS1=\"default\"", plan.candidate)  # we invent nothing else

    def test_remove_takes_the_block_and_leaves_the_rest(self):
        seed = self.seed()
        applied = bashrc.plan_apply(seed, "plain").candidate
        removal = bashrc.plan_remove(applied)
        self.assertTrue(removal.ok)
        self.assertEqual(removal.action, "remove")
        # The append separator blank line is honest residue (see plan_remove's docstring);
        # every user LINE survives untouched, in order.
        self.assertEqual(removal.candidate, seed + "\n")
        self.assertEqual(bashrc.plan_remove(seed).reason, bashrc.REASON_ABSENT)

    def test_diff_names_only_the_block(self):
        seed = self.seed()
        plan = bashrc.plan_apply(seed, "plain")
        diff = bashrc.diff_lines(seed, plan.candidate)
        added = [line for line in diff if line.startswith("+")]
        self.assertTrue(all("PS1=\"default\"" not in line for line in added))
        self.assertTrue(any("# BEGIN NHSD MANAGED" in line for line in added))
        self.assertEqual([line for line in diff if line.startswith("-") and not line.startswith("---")], [])

    def test_status_vocabulary(self):
        self.assertEqual(bashrc.plan_status(None), "absent")
        self.assertEqual(bashrc.plan_status("nothing here"), "absent")
        applied = bashrc.plan_apply("# a\n", "plain").candidate
        self.assertEqual(bashrc.plan_status(applied), "intact")
        # Breaking the footer marker leaves the region unclosed: no block exists (absent) and
        # the file is blocked — exactly what the view reports as a malformed finding.
        broken = applied.replace("# END NHSD", "# END  NHSD")
        self.assertEqual(bashrc.plan_status(broken), "absent")
        self.assertTrue(bashrc.parse_file(broken).blocked)


class PreviewTest(unittest.TestCase):
    """Previewing is pure string work against SAMPLE values. The file is never sourced, ever."""

    def sample(self, template, **kw):
        values = {"user": "mil", "host": "solaris", "cwd": "~/p"}
        values.update(kw)
        return bashrc.preview_text(template, **values)

    def test_static_tokens_substitute(self):
        self.assertEqual(self.sample(r"\w \$ "), "~/p $ ")
        self.assertEqual(self.sample(r"\u@\h:\w \$ "), "mil@solaris:~/p $ ")
        self.assertEqual(self.sample(r"\w \$ ", root=True), "~/p # ")
        self.assertEqual(self.sample(r"\u@\h:\w\n\$ "), "mil@solaris:~/p\n$ ")

    def test_colour_segments_survive_as_styled_text(self):
        segments = bashrc.preview_segments(bashrc.PRESETS[3].template, user="mil", host="h", cwd="~/p")
        self.assertIn(("green", "mil"), segments)
        self.assertIn(("bold blue", "~/p"), segments)
        plain = self.sample(bashrc.PRESETS[3].template)
        self.assertEqual(plain, "mil@solaris:~/p $ ")  # \[ \] contribute nothing visible

    def test_bracket_markers_are_invisible_and_cannot_leak(self):
        self.assertEqual(self.sample(r"\[\e[31m\]x"), "x")
        self.assertNotIn("\\", self.sample(r"\u@\h \w \$ "))

    def test_unknown_escapes_pass_through_verbatim(self):
        self.assertEqual(self.sample(r"\d \$ "), r"\d $ ")
        self.assertEqual(self.sample(r"\e"), r"\e")
        self.assertEqual(self.sample(r"\\\w"), r"\~/p")

    def test_preview_of_a_hostile_shape_is_still_inert_data(self):
        # The service only ever previews templates WE generated, but the function's promise is
        # stronger and pinned: even a substitution-shaped string returns as text, never runs.
        marker = Path(tempfile.gettempdir()) / "nhsd-preview-should-not-exist"
        hostile = f"$(touch {marker}) `id` \\u"
        self.assertEqual(self.sample(hostile), f"$(touch {marker}) `id` mil")
        self.assertFalse(marker.exists())

    def test_every_preset_previews_without_crash(self):
        for preset in bashrc.PRESETS:
            rendered = self.sample(preset.template)
            self.assertTrue(rendered)
            self.assertNotIn("$(", rendered)


class BackupsTest(XDGTestCase):
    """Backup naming, retention (newest 10), and the rule that foreign files are untouchable."""

    def root(self) -> Path:
        return self.env_root / "backups"

    def test_default_lives_under_the_nhsd_state_dir(self):
        self.assertEqual(bashrc.backups_dir(), self.env_root / "state" / "nhsd" / "bashrc-backups")

    def test_names_are_ordered_and_listed_newest_first(self):
        base = datetime(2026, 12, 13, 9, 0, 0)
        for offset in range(3):
            bashrc.create_backup(f"v{offset}\n", self.root(), now=base + timedelta(minutes=offset))
        names = [backup.name for backup in bashrc.list_backups(self.root())]
        self.assertEqual(len(names), 3)
        self.assertEqual(names, sorted(names, reverse=True))
        self.assertRegex(
            names[0], r"^bashrc-\d{8}T\d{6}Z-\d{5}\.bak$"
        )

    def test_keep_ten_prunes_oldest_and_never_foreign_files(self):
        base = datetime(2026, 12, 1, 10, 0, 0)
        for offset in range(13):
            bashrc.create_backup(f"v{offset}\n", self.root(), now=base + timedelta(seconds=offset))
        survivors = bashrc.list_backups(self.root())
        self.assertEqual(len(survivors), bashrc.BACKUP_KEEP)
        self.assertEqual(survivors[0].name > survivors[-1].name, True)
        # A hand-placed file in the directory is none of our business — not listed, not pruned:
        alien = self.root() / "notes.txt"
        alien.write_text("keep me")
        bashrc.prune_backups(self.root(), keep=0)
        self.assertTrue(alien.exists())
        self.assertEqual(bashrc.list_backups(self.root()), ())

    def test_backup_and_directory_modes(self):
        path = bashrc.create_backup("x\n", self.root())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.root().stat().st_mode & 0o777, 0o700)

    def test_missing_directory_is_not_an_error(self):
        self.assertEqual(bashrc.list_backups(self.env_root / "nowhere"), ())


class LoadTest(XDGTestCase):
    """Loading names its refusals. Non-UTF-8 and NUL are stops, never lossy decodes."""

    def file(self, name: str = ".bashrc") -> Path:
        return self.home / name

    def test_missing_is_the_normal_absent_state(self):
        loaded = bashrc.load_file(self.file())
        self.assertTrue(loaded.ok)
        self.assertFalse(loaded.exists)
        self.assertEqual(loaded.snapshot, bashrc.MISSING_SNAPSHOT)

    def test_reads_verbatim_text_and_mode_and_snapshot(self):
        path = self.file()
        path.write_text("a\r\nb\n", encoding="utf-8")
        path.chmod(0o640)
        loaded = bashrc.load_file(path)
        self.assertTrue(loaded.ok and loaded.exists)
        self.assertEqual(loaded.text, "a\r\nb\n")  # CRLF kept byte-verbatim: never normalised
        self.assertEqual(loaded.mode, 0o640)
        self.assertEqual(loaded.snapshot, hashlib.sha256("a\r\nb\n".encode("utf-8")).hexdigest())

    def test_non_utf8_is_named(self):
        path = self.file()
        path.write_bytes(b"# ok\nexport L=\xff\xfe\n")
        loaded = bashrc.load_file(path)
        self.assertFalse(loaded.ok)
        self.assertEqual(loaded.reason, bashrc.REASON_NOT_UTF8)
        self.assertTrue(loaded.exists)

    def test_nul_bytes_are_named(self):
        path = self.file()
        path.write_bytes(b"# ok\n\x00\n")
        self.assertEqual(bashrc.load_file(path).reason, bashrc.REASON_BINARY)

    def test_oversize_is_named(self):
        path = self.file()
        path.write_bytes(b"x" * (bashrc.MAX_FILE_BYTES + 1))
        self.assertEqual(bashrc.load_file(path).reason, bashrc.REASON_TOO_LARGE)


class WritePipelineTest(XDGTestCase):
    """backup-first, atomic, permission-preserving, disk-verified — the whole point of BM1."""

    def file(self) -> Path:
        return self.home / ".bashrc"

    def test_create_when_absent_makes_only_the_block_at_0600(self):
        plan = bashrc.plan_apply(None, "plain")
        result = bashrc.write_file(plan.candidate, plan.snapshot, self.file(),
                                   backup_dir=self.env_root / "backups")
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(self.file().read_text(), plan.candidate)
        self.assertEqual(self.file().stat().st_mode & 0o777, 0o600)
        self.assertIsNone(result.backup)  # nothing to back up: we create, not clobber

    def test_existing_write_backs_up_first_and_keeps_the_mode(self):
        path = self.file()
        path.write_text("original\n", encoding="utf-8")
        path.chmod(0o640)
        loaded = bashrc.load_file(path)
        backups = self.env_root / "backups"
        plan = bashrc.plan_apply(loaded.text, "color")
        result = bashrc.write_file(plan.candidate, loaded.snapshot, path, backup_dir=backups)
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(result.backup.read_text(), "original\n")  # the OLD bytes, copied first
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)       # mode bits survive
        self.assertEqual(path.read_text(), plan.candidate)
        self.assertNotIn(".nhsd-bashrc-", [p.name for p in self.home.iterdir()])  # no temp litter

    def test_changed_on_disk_refuses_and_touches_nothing(self):
        path = self.file()
        path.write_text("v1\n", encoding="utf-8")
        stale = bashrc.load_file(path)
        path.write_text("the user saved a new version\n", encoding="utf-8")
        result = bashrc.write_file("our candidate", stale.snapshot, path,
                                   backup_dir=self.env_root / "backups")
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, bashrc.REASON_CHANGED)
        self.assertEqual(path.read_text(), "the user saved a new version\n")

    def test_plan_that_saw_no_file_refuses_a_file_that_appeared(self):
        path = self.file()
        plan = bashrc.plan_apply(None, "plain")  # snapshot: MISSING
        path.write_text("appeared meanwhile\n", encoding="utf-8")
        result = bashrc.write_file(plan.candidate, plan.snapshot, path,
                                   backup_dir=self.env_root / "backups")
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, bashrc.REASON_CHANGED)
        self.assertEqual(path.read_text(), "appeared meanwhile\n")

    def test_non_utf8_target_refuses_without_rewriting(self):
        path = self.file()
        raw = b"# user\nexport L=\xff\xfe\n"
        path.write_bytes(raw)
        result = bashrc.write_file("clean", bashrc.MISSING_SNAPSHOT, path,
                                   backup_dir=self.env_root / "backups")
        self.assertEqual((result.ok, result.reason), (False, bashrc.REASON_NOT_UTF8))
        self.assertEqual(path.read_bytes(), raw)  # bytes stand: no lossy decode, no rewrite

    def test_unreadable_target_refuses_by_name(self):
        path = self.file()
        path.write_text("secret\n", encoding="utf-8")
        path.chmod(0o000)
        try:
            loaded = bashrc.load_file(path)
            result = bashrc.write_file("x", loaded.snapshot, path,
                                       backup_dir=self.env_root / "backups")
            self.assertEqual((result.ok, result.reason), (False, bashrc.REASON_UNREADABLE))
        finally:
            path.chmod(0o600)

    def test_no_temp_left_behind_when_the_write_fails(self):
        path = self.home / "nowhere" / ".bashrc"  # parent does not exist -> mkstemp fails
        result = bashrc.write_file("x", bashrc.MISSING_SNAPSHOT, path,
                                   backup_dir=self.env_root / "backups")
        self.assertEqual((result.ok, result.reason), (False, bashrc.REASON_WRITE_FAILED))
        self.assertEqual(list((self.home / "nowhere").glob(".nhsd-bashrc-*")) if (self.home / "nowhere").exists() else [], [])

    def test_make_backup_false_writes_without_copies(self):
        path = self.file()
        path.write_text("original\n", encoding="utf-8")
        snapshot = bashrc.load_file(path).snapshot
        result = bashrc.write_file("new\n", snapshot, path,
                                   backup_dir=self.env_root / "backups", make_backup=False)
        self.assertTrue(result.ok)
        self.assertIsNone(result.backup)
        self.assertEqual(bashrc.list_backups(self.env_root / "backups"), ())

    def test_restore_round_trip_backs_up_before_overwriting(self):
        path = self.file()
        backups = self.env_root / "backups"
        path.write_text("v1\n", encoding="utf-8")
        first = bashrc.write_file("v2\n", bashrc.load_file(path).snapshot, path, backup_dir=backups)
        original = first.backup
        self.assertTrue(first.ok)
        self.assertEqual(path.read_text(), "v2\n")
        path.chmod(0o640)  # restore lands through the SAME pipeline: the live mode survives
        result = bashrc.restore_backup(original, bashrc.load_file(path).snapshot, path,
                                       backup_dir=backups)
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(path.read_text(), "v1\n")
        self.assertEqual(result.backup.read_text(), "v2\n")  # the pre-restore state is itself saved
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)

    def test_restore_refuses_a_corrupt_or_stale_case(self):
        path = self.file()
        path.write_text("live\n", encoding="utf-8")
        backups = self.env_root / "backups"
        backup = bashrc.create_backup("good\n", backups)
        self.assertFalse(bashrc.restore_backup(backup, "deadbeef", path,
                                               backup_dir=backups).ok)
        self.assertEqual(path.read_text(), "live\n")
        alien = backups / ("x" + backup.name)  # not our name pattern: not even a backup to us
        alien.write_text("alien\n", encoding="utf-8")
        corrupt = backups / backup.name
        corrupt.write_bytes(b"\xff\xfe")
        self.assertEqual(
            bashrc.restore_backup(corrupt, bashrc.load_file(path).snapshot, path,
                                  backup_dir=backups).reason,
            bashrc.REASON_NOT_UTF8,
        )
        self.assertEqual(path.read_text(), "live\n")


class TempFileTest(XDGTestCase):
    """The syntax-check seam: argv data out, throwaway file in, nothing left behind."""

    def test_argv_is_a_list_built_from_the_module_constant(self):
        self.assertEqual(bashrc.syntax_argv("/tmp/x"), [bashrc.BASH, "-n", "/tmp/x"])

    def test_check_file_is_private_and_removable(self):
        path = bashrc.write_check_file("PS1='x'\n", str(self.env_root))
        self.assertIsNotNone(path)
        self.assertEqual(Path(path).stat().st_mode & 0o777, 0o600)
        bashrc.remove_check_file(path)
        self.assertFalse(Path(path).exists())

    def test_check_dir_is_the_state_root_outside_the_repo(self):
        directory = bashrc.check_dir()
        self.assertIsNotNone(directory)
        self.assertEqual(Path(directory), self.env_root / "state" / "nhsd")
        repo = Path(__file__).resolve().parent.parent
        self.assertNotIn(str(repo), directory)

    def test_remove_is_silent_on_absence(self):
        bashrc.remove_check_file(str(self.env_root / "gone"))  # must not raise


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
