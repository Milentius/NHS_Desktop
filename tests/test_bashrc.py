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


class BlockIdValidationTest(XDGTestCase):
    """BM4's one free fix (owner ruling 2026-12-30): the writer refuses an unparseable block id.

    `block_lines` used to format ANY string it was handed, so an out-of-grammar name wrote a
    header `parse_file` cannot match: the block was invisible, `plan_status` answered `absent`,
    no finding was raised, and the next Apply appended a second orphan-looking region. Silence
    is the one answer this service is not allowed. The refusal lives in the single writer, so no
    caller — including the section-naming door BM5 will add — can reopen the hole.

    The character class is UNCHANGED by this: the validator is built from the parser's own
    `_BLOCK_ID`, so what was legal stays legal and only what the parser already could not read
    is now refused out loud (widening or narrowing it would be a different ruling).
    """

    def file(self) -> Path:
        return self.home / ".bashrc"

    # -- the legal class, exactly as the grammar spells it ------------------------------------------

    def test_every_legal_spelling_still_writes_and_reads_back(self):
        legal = ("prompt", "a", "aliases", "my.section", "my_section", "my-section",
                 "z" * 32, "a0", "x.-")
        for block_id in legal:
            with self.subTest(block_id=block_id):
                block = bashrc.block_lines(block_id, ["PS1='x'"])
                parsed = bashrc.parse_file("\n".join(block) + "\n")
                self.assertEqual(parsed.findings, ())
                self.assertIsNotNone(parsed.block(block_id))
                self.assertTrue(parsed.block(block_id).intact)
                self.assertEqual(bashrc.plan_status("\n".join(block) + "\n", block_id), "intact")

    def test_the_single_character_class_boundaries_are_untouched(self):
        """1 and 32 characters in, 33 out; lowercase lead only; the punctuation set exactly."""
        self.assertTrue(bashrc.block_lines("a", ["x"]))
        self.assertTrue(bashrc.block_lines("z" * 32, ["x"]))
        for too_long in ("z" * 33,):
            with self.assertRaises(ValueError):
                bashrc.block_lines(too_long, ["x"])
        for lead in ("9lives", "-lead", ".lead", "_lead"):
            with self.subTest(lead=lead):
                with self.assertRaises(ValueError):
                    bashrc.block_lines(lead, ["x"])
        for body in ("a1._-",):
            self.assertTrue(bashrc.block_lines(body, ["x"]))
        for bad in ("a b", "a/b", "a;b", "a=b", "A", "Abc", "UPPER", "", "nhsd:bashrc:prompt"):
            with self.subTest(block_id=bad):
                with self.assertRaises(ValueError):
                    bashrc.block_lines(bad, ["x"])

    # -- the refusal names the id, and nothing is written -------------------------------------------

    def test_the_refusal_names_the_id(self):
        with self.assertRaises(ValueError) as caught:
            bashrc.block_lines("My Aliases", ["PS1='x'"])
        message = str(caught.exception)
        self.assertIn("My Aliases", message, f"the refusal does not name the id: {message!r}")
        self.assertIn("block id", message)

    def test_render_block_inherits_the_refusal_from_the_single_writer(self):
        """`render_block` is the single writer of blocks; it must not bypass the door."""
        with self.assertRaises(ValueError) as caught:
            bashrc.render_block("UPPER", bashrc.PRESETS[0])
        self.assertIn("UPPER", str(caught.exception))

    def test_an_illegal_id_is_refused_before_any_file_write(self):
        """The owner's condition, proven on the filesystem: raise first, bytes and backups after.

        The planner reaches the writer while building its candidate, so an illegal id never even
        returns a Plan — and the point of this test is that the file it would have written is
        byte-identical and the backup directory was never created.
        """
        path = self.file()
        path.write_text("original\n", encoding="utf-8")
        before = path.read_bytes()
        backups = self.env_root / "backups"
        for call in (
            lambda: bashrc.plan_apply("original\n", "plain", "My Aliases"),
            lambda: bashrc.plan_apply(None, "plain", "My Aliases"),  # the create path too
            lambda: bashrc.plan_insert_block("original\n", 0, preset_id="plain",
                                             block_id="My Aliases"),
            lambda: bashrc.render_block("My Aliases", bashrc.PRESETS[0]),
        ):
            with self.assertRaises(ValueError):
                call()
            self.assertEqual(path.read_bytes(), before, "an illegal id reached the file")
            self.assertFalse(backups.exists(), "an illegal id reached the backup dir")

    def test_a_legal_second_id_still_coexists(self):
        """Not a widening: the grammar always allowed this, and the refusal must not eat it."""
        first = bashrc.render_block("prompt", bashrc.PRESETS[0])
        second = bashrc.render_block("aliases", bashrc.PRESETS[1])
        text = "\n".join(first) + "\n" + "\n".join(second) + "\n"
        parsed = bashrc.parse_file(text)
        self.assertEqual(parsed.findings, ())
        self.assertFalse(parsed.blocked)
        self.assertTrue(parsed.block("prompt").intact)
        self.assertTrue(parsed.block("aliases").intact)
        plan = bashrc.plan_apply(text, "color", "prompt")
        self.assertTrue(plan.ok)
        self.assertEqual(plan.action, "replace")
        self.assertIn("prompt preset: color", plan.candidate)      # prompt replaced
        self.assertIn("prompt preset: userhost", plan.candidate)   # aliases untouched, verbatim
        self.assertIn("\n".join(second), plan.candidate)


class CommentRewordMigrationTest(unittest.TestCase):
    """BM2 ruling C: the promise text changed; BM1-era blocks must survive that honestly.

    The ownership hash is self-consistent (header over the body as written), so rewording
    what NEW blocks say cannot retroactively flag OLD files as edited. These tests carry a
    hand-written old-shape body — the exact BM1 sentences, frozen here as the artifact —
    proving: intact parse, working removal, and a first-apply that migrates the comments
    through a diff touching no other line. A second apply then noops again.
    """

    OLD_BODY = [
        "# NHS Desktop BashRC Manager - prompt preset: plain (Plain path)",
        "# These lines are managed by nhsd: editing them makes nhsd report this block as",
        "# edited and refuse to overwrite it. nhsd never deletes or rewrites lines it did not write.",
        "PS1='\\w \\$ '",
    ]

    def seed(self) -> str:
        header = ("# BEGIN NHSD MANAGED (nhsd:bashrc:prompt; managed-by=nhsd; sha256="
                  + bashrc.compute_hash(self.OLD_BODY) + ")")
        return ("# user line\n" + "\n".join([header, *self.OLD_BODY,
                                             "# END NHSD MANAGED (nhsd:bashrc:prompt)"]) + "\n")

    def test_new_blocks_carry_the_two_promise_sentences(self):
        body = bashrc.block_body(bashrc.PRESETS[0])
        text = "\n".join(body)
        self.assertIn("belongs to nhsd", text)
        self.assertIn("you direct it to", text)           # the two-party promise, in the file
        self.assertNotIn("never deletes or rewrites lines it did not write", text)

    def test_old_block_is_intact_not_flagged_edited(self):
        text = self.seed()
        parsed = bashrc.parse_file(text)
        block = parsed.block("prompt")
        self.assertTrue(block.intact, "our rewording must not orphan a BM1-era block")
        self.assertEqual(bashrc.plan_status(text), "intact")
        self.assertEqual(parsed.findings, ())

    def test_old_block_removes_through_the_normal_door(self):
        plan = bashrc.plan_remove(self.seed())
        self.assertTrue(plan.ok)
        self.assertEqual(plan.action, "remove")
        self.assertEqual(plan.candidate, "# user line\n")

    def test_first_apply_migrates_comments_only_then_noops(self):
        text = self.seed()
        plan = bashrc.plan_apply(text, "plain")
        self.assertTrue(plan.ok)
        self.assertEqual(plan.action, "replace", "different body text is not a noop — it is the migration")
        diff = bashrc.diff_lines(text, plan.candidate)
        for line in diff:
            if line.startswith(("+", "-")) and not line.startswith(("+++", "---")):
                self.assertTrue(line.lstrip("+-").strip().startswith("#"),
                                f"the migration touched a non-comment line: {line!r}")
        self.assertIn("PS1='\\w \\$ '", plan.candidate)  # the assignment line survives, unmoved
        again = bashrc.plan_apply(plan.candidate, "plain")
        self.assertEqual(again.action, "noop")
        self.assertEqual(again.candidate, plan.candidate)  # idempotent after migration


class ForeignBlockTest(unittest.TestCase):
    """BM2: the `NHSD-*` foreign marker family is detected conservatively, never auto-fixed."""

    OWUI = ("# BEGIN NHSD-OWUI-ENV\nif [ -f x ]; then\n  . x\nfi\n# END NHSD-OWUI-ENV\n")

    def test_closed_pair_spans_the_region(self):
        spans = bashrc.foreign_spans("a\n" + self.OWUI + "b\n")
        self.assertEqual(len(spans), 1)
        self.assertEqual((spans[0].tag, spans[0].start, spans[0].end), ("NHSD-OWUI-ENV", 1, 5))

    def test_unclosed_runs_to_end_of_file(self):
        spans = bashrc.foreign_spans("a\n# BEGIN NHSD-X\nkept\n")
        self.assertEqual([(s.start, s.end) for s in spans], [(1, 2)])

    def test_mismatched_close_keeps_the_region_open(self):
        spans = bashrc.foreign_spans("# BEGIN NHSD-A\nx\n# END NHSD-B\ny\n")
        self.assertEqual([(s.tag, s.start, s.end) for s in spans], [("NHSD-A", 0, 3)])

    def test_orphan_end_marks_its_own_line(self):
        spans = bashrc.foreign_spans("a\n# END NHSD-GONE\nb\n")
        self.assertEqual([(s.start, s.end) for s in spans], [(1, 1)])

    def test_prose_markers_are_not_markers(self):
        text = "# begin NHSD-thing\n# BEGIN nhsd-thing\n# BEGIN NHSD lower\nrun\n"
        self.assertEqual(bashrc.foreign_spans(text), ())

    def test_nhsd_own_grammars_are_not_foreign(self):
        applied = bashrc.plan_apply(None, "plain").candidate
        text = applied + "# BEGIN NHSD TAKEOVER (k)\nx\n# END NHSD TAKEOVER (k)\n"
        self.assertEqual(bashrc.foreign_spans(text), ())

    def test_owned_region_names_every_protected_kind(self):
        managed = bashrc.plan_apply(None, "plain").candidate
        self.assertEqual(bashrc.owned_region(managed, 2, 2)[0], "managed")
        take = "# BEGIN NHSD TAKEOVER (keep)\nx\n# END NHSD TAKEOVER (keep)\n"
        self.assertEqual(bashrc.owned_region(take, 1, 1), ("takeover", "keep"))
        self.assertEqual(bashrc.owned_region(self.OWUI, 2, 2), ("foreign:NHSD-OWUI-ENV", "NHSD-OWUI-ENV"))
        self.assertIsNone(bashrc.owned_region(self.OWUI, 5, 5))  # END line is inside the span
        self.assertIsNone(bashrc.owned_region("free\nlines\n", 0, 1))


class BuilderTest(unittest.TestCase):
    """BM2 ruling B: the closed segment grammar — nothing it emits can execute, ever."""

    def test_only_the_classic_16_exist_in_the_table(self):
        self.assertEqual(len(bashrc.ANSI_16), 16)
        self.assertEqual(len({name for name, _code in bashrc.ANSI_16}), 16)
        codes = {code for _name, code in bashrc.ANSI_16}
        self.assertTrue(codes <= {str(c) for c in list(range(30, 38)) + list(range(90, 98))},
                        "no 256-colour or truecolour shapes are reachable from the table")

    def test_every_combination_is_safe_data(self):
        # 2^4 segment/colour flags x (16 colours + default)^3: the whole generator surface.
        names = [name for name, _code in bashrc.ANSI_16] + [None]
        for userhost in (False, True):
            for path in (False, True):
                for dollar in (False, True):
                    for colour in (False, True):
                        if not colour and names is not None and dollar:
                            pass  # colour off: dropdown values must not leak codes either
                        for uh in names:
                            for pw in names:
                                for dl in names:
                                    template = bashrc.builder_template(
                                        userhost=userhost, path=path, dollar=dollar,
                                        colour=colour, userhost_color=uh, path_color=pw,
                                        dollar_color=dl)
                                    if not (userhost or path or dollar):
                                        self.assertEqual(template, "")
                                        continue
                                    self.assertTrue(bashrc.template_is_safe(template))
                                    self.assertNotIn("$(", template)
                                    self.assertNotIn("`", template)
                                    if not colour:
                                        self.assertNotIn("\\e[", template,
                                                         "colour OFF must emit no codes at all")
                                    if uh and userhost and colour:
                                        self.assertIn("\\u@\\h", template)

    def test_segment_grammar(self):
        self.assertEqual(bashrc.builder_template(userhost=True, path=True, dollar=True),
                         r"\u@\h:\w \$ ")
        self.assertEqual(bashrc.builder_template(path=True, dollar=True), r"\w \$ ")
        self.assertEqual(bashrc.builder_template(userhost=True), r"\u@\h ")  # colon only between
        self.assertEqual(bashrc.builder_template(userhost=True, dollar=True), r"\u@\h \$ ")
        built = bashrc.builder_template(userhost=True, colour=True, userhost_color="bright green")
        self.assertEqual(built, r"\[\e[0;92m\]\u@\h\[\e[0m\] ")

    def test_unknown_colour_name_degrades_to_plain_segment(self):
        built = bashrc.builder_template(path=True, colour=True, path_color="neon pink")
        self.assertEqual(built, r"\w ")  # never invented styling, never dropped text

    def test_generated_template_previews_and_writes_as_preset(self):
        template = bashrc.builder_template(userhost=True, path=True, dollar=True, colour=True,
                                           userhost_color="green", path_color="blue")
        custom = bashrc.Preset("userhost", bashrc.builder_label(userhost=True, path=True,
                                                                dollar=True, colour=True), template)
        rendered = bashrc.preview_text(custom.template, user="mi", host="sol", cwd="~/p")
        self.assertEqual(rendered, "mi@sol:~/p $ ")
        plan = bashrc.plan_apply("# u\n", custom.id, preset=custom)
        self.assertTrue(plan.ok)
        self.assertIn("PS1='" + template + "'", plan.candidate)
        self.assertEqual(bashrc.plan_status(plan.candidate), "intact")

    def test_unsafe_template_refuses_and_proves_no_substitution_ran(self):
        marker = Path(tempfile.gettempdir()) / "nhsd-builder-probe-should-not-exist"
        hostile = bashrc.Preset("userhost", "x", f"\\w $(touch {marker}) ")
        self.assertFalse(bashrc.template_is_safe(hostile.template))
        plan = bashrc.plan_apply("# u\n", "userhost", preset=hostile)
        self.assertFalse(plan.ok)
        self.assertEqual(plan.reason, bashrc.REASON_UNSAFE_TEMPLATE)
        self.assertFalse(marker.exists())  # BM1's probe, re-aimed at the builder's door

    def test_apostrophe_is_refused_not_quoted_around(self):
        plan = bashrc.plan_apply("# u\n", "userhost", preset=bashrc.Preset("userhost", "x", r"it's $PWD "))
        self.assertEqual(plan.reason, bashrc.REASON_UNSAFE_TEMPLATE)

    def test_builder_label_lists_segments_only(self):
        self.assertEqual(bashrc.builder_label(userhost=True, path=True, dollar=True, colour=True),
                         "built: user@host+path+dollar+colour")
        self.assertEqual(bashrc.builder_label(path=True), "built: path")

    def test_bright_preview_styles_resolve(self):
        segments = bashrc.preview_segments(r"\[\e[0;94m\]\w\[\e[0m\]", user="u", host="h", cwd="~/p")
        self.assertIn(("bright blue", "~/p"), segments)


class UserLineCommentPlanTest(unittest.TestCase):
    """BM2 ruling C: the comment door — whole lines, verbatim bytes, guarded by ownership."""

    def test_round_trip_is_byte_exact_including_crlf(self):
        src = "cmd1\n  cmd2\r\ncmd3\n"
        done = bashrc.plan_user_comment(src, 0, 2, comment=True)
        self.assertTrue(done.ok)
        self.assertEqual(done.action, "comment")
        self.assertEqual(done.candidate, "#cmd1\n#  cmd2\r\n#cmd3\n")
        back = bashrc.plan_user_comment(done.candidate, 0, 2, comment=False)
        self.assertEqual(back.candidate, src)
        self.assertEqual(back.action, "uncomment")

    def test_blank_lines_are_never_written_on(self):
        src = "a\n\n\n b\n"
        plan = bashrc.plan_user_comment(src, 0, 3, comment=True)
        self.assertEqual(plan.candidate, "#a\n\n\n# b\n")

    def test_already_commented_region_is_a_honest_noop(self):
        src = "# a\n#b\n"
        plan = bashrc.plan_user_comment(src, 0, 1, comment=True)
        self.assertTrue(plan.ok)
        self.assertEqual((plan.action, plan.reason), ("noop", bashrc.REASON_NOTHING))
        # mixed: only the bare line changes
        plan2 = bashrc.plan_user_comment("# a\nb\n", 0, 1, comment=True)
        self.assertEqual(plan2.candidate, "# a\n#b\n")

    def test_uncomment_leaves_untouched_what_is_not_a_comment(self):
        plan = bashrc.plan_user_comment("run\nkeep\n", 0, 1, comment=False)
        self.assertEqual((plan.action, plan.reason), ("noop", bashrc.REASON_NOTHING))
        partial = bashrc.plan_user_comment("run\n#keep\n", 0, 1, comment=False)
        self.assertEqual(partial.candidate, "run\nkeep\n")

    def test_every_protected_region_refuses_by_name(self):
        managed = bashrc.plan_apply(None, "plain").candidate
        inner = managed.splitlines().index("PS1='\\w \\$ '")
        self.assertEqual(bashrc.plan_user_comment(managed, inner, inner, True).reason,
                         bashrc.REASON_INSIDE_MANAGED)
        owui = "x\n# BEGIN NHSD-OWUI-ENV\nexport A=1\n# END NHSD-OWUI-ENV\n"
        self.assertEqual(bashrc.plan_user_comment(owui, 2, 2, True).reason,
                         bashrc.REASON_FOREIGN_BLOCK)
        take = "# BEGIN NHSD TAKEOVER (k)\nx\n# END NHSD TAKEOVER (k)\n"
        self.assertEqual(bashrc.plan_user_comment(take, 1, 1, False).reason,
                         bashrc.REASON_FOREIGN_BLOCK)

    def test_range_and_load_refusals_change_nothing(self):
        self.assertEqual(bashrc.plan_user_comment(None, 0, 1, True).reason, bashrc.REASON_ABSENT)
        self.assertEqual(bashrc.plan_user_comment("a\n", 1, 0, True).reason, bashrc.REASON_BAD_RANGE)
        self.assertEqual(bashrc.plan_user_comment("a\n", 0, 9, True).reason, bashrc.REASON_BAD_RANGE)
        big = "x" * (bashrc.MAX_FILE_BYTES + 1)
        self.assertEqual(bashrc.plan_user_comment(big, 0, 0, True).reason, bashrc.REASON_TOO_LARGE)

    def test_a_line_touching_the_block_boundary_refuses(self):
        applied = "top\n" + bashrc.plan_apply(None, "plain").candidate
        first = next(i for i, line in enumerate(applied.splitlines())
                     if line.startswith("# BEGIN NHSD MANAGED"))
        self.assertEqual(bashrc.plan_user_comment(applied, first - 1, first, True).reason,
                         bashrc.REASON_INSIDE_MANAGED)
        # the user line just ABOVE the block is plain: allowed, and it is exactly that line
        ok = bashrc.plan_user_comment(applied, first - 1, first - 1, True)
        self.assertEqual(ok.action, "comment")

    def test_no_force_parameter_exists_on_the_user_line_door(self):
        # The scope guard is structural, not a default: forcing foreign/managed lines is not
        # even expressible against this planner (ruling C/F: foreign blocks untouchable here).
        with self.assertRaises(TypeError):
            bashrc.plan_user_comment("a\n", 0, 0, True, force=True)


class InsertPlanTest(unittest.TestCase):
    """BM2 ruling C: insert-before/after at the user's chosen line — as a single moved block."""

    SEED = 'PS1="\\u@\\h:x"\nalias ll="ls -l"\nexport EDITOR=vim\n'

    def insert(self, text, line, *, where, **kw):
        kw.setdefault("preset_id", "plain")
        return bashrc.plan_insert_block(text, line, where=where, **kw)

    def test_before_and_after_land_where_the_selection_says(self):
        before = self.insert(self.SEED, 1, where="before")
        self.assertTrue(before.ok)
        lines = before.candidate.splitlines()
        self.assertTrue(lines[1].startswith("# BEGIN NHSD MANAGED"))
        after = self.insert(self.SEED, 1, where="after")
        self.assertTrue(after.candidate.splitlines()[2].startswith("# BEGIN NHSD MANAGED"))

    def test_other_lines_survive_verbatim(self):
        plan = self.insert(self.SEED, 2, where="after")
        for line in ('PS1="\\u@\\h:x"', 'alias ll="ls -l"', "export EDITOR=vim"):
            self.assertIn(line, plan.candidate.splitlines())

    def test_existing_block_is_moved_never_stacked(self):
        applied = bashrc.plan_apply(self.SEED, "plain").candidate  # block appended at end
        moved = self.insert(applied, 0, where="before")
        self.assertTrue(moved.ok, moved.reason)
        self.assertEqual(moved.candidate.count("# BEGIN NHSD MANAGED"), 1)
        self.assertEqual(moved.candidate.count("# END NHSD MANAGED"), 1)
        self.assertTrue(moved.candidate.startswith("# BEGIN NHSD MANAGED"), "now at the anchor")
        for line in ('PS1="\\u@\\h:x"', 'alias ll="ls -l"', "export EDITOR=vim"):
            self.assertIn(line, moved.candidate.splitlines())

    def test_last_wins_assignment_below_warns_with_line_numbers(self):
        # The block goes ABOVE a user PS1: bash will keep the user's later assignment.
        plan = self.insert(self.SEED, 0, where="before")
        self.assertEqual([kind for kind, _n in plan.warnings], ["later-ps1"])
        below = plan.warnings[0][1]
        self.assertEqual(plan.candidate.splitlines()[below - 1], 'PS1="\\u@\\h:x"')
        # The block BELOW every assignment: no warning (ours is last).
        self.assertEqual(self.insert(self.SEED, 2, where="after").warnings, ())
        # An `export PS1=` spelling is caught too: the block (8 lines in BM2) moves it below us
        exported = "export PS1='\\w'\nline\n"
        block_lines = len(bashrc.render_block("prompt", bashrc.PRESETS[0]))
        self.assertEqual(self.insert(exported, 0, where="before").warnings,
                         (("later-ps1", block_lines + 1),))

    def test_anchor_inside_protected_regions_refuses(self):
        owui = "# BEGIN NHSD-OWUI-ENV\nexport A=1\n# END NHSD-OWUI-ENV\nb\n"
        self.assertEqual(self.insert(owui, 1, where="before").reason, bashrc.REASON_FOREIGN_BLOCK)
        managed = bashrc.plan_apply(None, "plain").candidate
        inner = managed.splitlines().index("PS1='\\w \\$ '")
        self.assertEqual(self.insert(managed, inner, where="before").reason,
                         bashrc.REASON_INSIDE_MANAGED)

    def test_hand_author_header_never_forceable(self):
        text = "# BEGIN NHSD MANAGED (nhsd:bashrc:prompt)\necho mine\n# END NHSD MANAGED (nhsd:bashrc:prompt)\nb\n"
        refusal = self.insert(text, 3, where="after")
        self.assertEqual(refusal.reason, bashrc.REASON_HAND_AUTHORED)
        forced = self.insert(text, 3, where="after", force=True)
        self.assertEqual(forced.reason, bashrc.REASON_HAND_AUTHORED)  # overrule does NOT reach

    def test_edited_block_refuses_unless_forced_and_foreign_still_blocked(self):
        applied = bashrc.plan_apply(self.SEED, "plain").candidate
        tampered = applied.replace("PS1='\\w \\$ '", "PS1='oops")
        self.assertEqual(self.insert(tampered, 0, where="before").reason, bashrc.REASON_EDITED)
        forced = self.insert(tampered, 0, where="before", force=True)
        self.assertTrue(forced.ok)
        self.assertEqual(forced.candidate.count("# BEGIN NHSD MANAGED"), 1)
        # even with force, the foreign blacklist holds: the OWUI block survives untouched
        owui_file = "# BEGIN NHSD-OWUI-ENV\nexport A=1\n# END NHSD-OWUI-ENV\n" + applied
        self.assertEqual(self.insert(owui_file, 1, where="after").reason,
                         bashrc.REASON_FOREIGN_BLOCK)
        away = self.insert(owui_file, 4, where="after")  # user line after everything: allowed
        self.assertTrue(away.ok)
        self.assertIn("# BEGIN NHSD-OWUI-ENV", away.candidate)  # the blacklisted bytes ride whole

    def test_blocked_marker_graph_refuses_the_move(self):
        broken = bashrc.plan_apply(self.SEED, "plain").candidate.replace(
            "# END NHSD MANAGED (nhsd:bashrc:prompt)", "")
        self.assertEqual(self.insert(broken, 0, where="before").reason, bashrc.REASON_BLOCKED_FILE)

    def test_degenerate_inputs_refuse(self):
        self.assertEqual(self.insert(None, 0, where="before").action, "create")
        self.assertEqual(self.insert(self.SEED, 0, where="sideways").reason, bashrc.REASON_BAD_RANGE)
        self.assertEqual(self.insert(self.SEED, 0, where="before", preset_id="nope").reason,
                         bashrc.REASON_UNKNOWN_PRESET)
        hostile = bashrc.Preset("plain", "x", "$(touch /tmp/nope) ")
        self.assertEqual(self.insert(self.SEED, 0, where="before", preset=hostile).reason,
                         bashrc.REASON_UNSAFE_TEMPLATE)


class ForceDoorTest(unittest.TestCase):
    """BM2 ruling D: Overwrite is per-action and ours-only — the defaults change nothing."""

    def edited_file(self) -> str:
        applied = bashrc.plan_apply("# user\n", "plain").candidate
        return applied.replace("PS1='\\w \\$ '", "PS1='oops")

    def test_default_behaviour_is_untouched(self):
        text = self.edited_file()
        self.assertEqual(bashrc.plan_apply(text, "plain").reason, bashrc.REASON_EDITED)
        self.assertEqual(bashrc.plan_remove(text).reason, bashrc.REASON_EDITED)

    def test_force_replaces_our_own_edited_block(self):
        plan = bashrc.plan_apply(self.edited_file(), "color", force=True)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.action, "replace")
        self.assertIn(bashrc.PRESETS[3].template, plan.candidate)

    def test_force_cannot_cross_the_hand_author_or_agent_lines(self):
        hand = "# BEGIN NHSD MANAGED (nhsd:bashrc:prompt)\necho mine\n# END NHSD MANAGED (nhsd:bashrc:prompt)\n"
        self.assertEqual(bashrc.plan_apply(hand, "plain", force=True).reason,
                         bashrc.REASON_HAND_AUTHORED)
        body = ["PS1='f'"]
        foreign = ("# BEGIN NHSD MANAGED (nhsd:bashrc:prompt; managed-by=othership; sha256="
                   + bashrc.compute_hash(body) + ")\nPS1='f'\n"
                   + "# END NHSD MANAGED (nhsd:bashrc:prompt)\n")
        self.assertEqual(bashrc.plan_apply(foreign, "plain", force=True).reason,
                         bashrc.REASON_HAND_AUTHORED)
        self.assertEqual(bashrc.plan_remove(foreign, force=True).reason,
                         bashrc.REASON_HAND_AUTHORED)

    def test_forced_candidate_still_round_trips_the_parser(self):
        plan = bashrc.plan_apply(self.edited_file(), "color", force=True)
        self.assertEqual(bashrc.plan_status(plan.candidate), "intact")


class OverrideFormatTest(unittest.TestCase):
    """BM3 (ruling BM3-b): the saved-builder-state grammar — round trip, strict refusal, safety.

    One config value is seven `;`-joined pairs in ONE order (`userhost`, `path`, `dollar`, `colour`
    as `0|1`, then `userhost_color`, `path_color`, `dollar_color` as `default` or an exact
    `bashrc.ANSI_16` name). The decoder is strict, so the ONLY thing a config can carry is builder
    state: a raw PS1 template — including a `$(...)` — is not expressible, and what the app
    regenerates is always `builder_template`'s own product. Every refusal below is checked
    individually (one deviation, one `None`), never as a blanket "bad values fail".
    """

    GOOD = ("userhost=1;path=1;dollar=1;colour=1;userhost_color=green;path_color=blue;"
            "dollar_color=default")

    def state(self, **over):
        base = {"userhost": True, "path": True, "dollar": True, "colour": True,
                "userhost_color": "green", "path_color": "blue", "dollar_color": None}
        base.update(over)
        return base

    # -- the round trip ---------------------------------------------------------------------------

    def test_encode_decode_round_trips_the_builder_shape(self):
        for colour_on in (False, True):
            for name in [n for n, _code in bashrc.ANSI_16] + [None]:
                state = self.state(colour=colour_on, userhost_color=name, dollar_color=None)
                text = bashrc.override_state_to_str(state)
                self.assertEqual(bashrc.override_state_from_str(text), state,
                                 f"{text!r} did not round trip")

    def test_encoded_value_is_the_seven_pairs_in_the_ruled_order(self):
        self.assertEqual(bashrc.override_state_to_str(self.state(colour=False, userhost_color=None,
                                                                 path_color=None, dollar_color=None)),
                         "userhost=1;path=1;dollar=1;colour=0;userhost_color=default;"
                         "path_color=default;dollar_color=default")
        self.assertEqual(self.GOOD, bashrc.override_state_to_str(self.state()))

    def test_default_arrives_as_none_which_is_what_the_builder_state_means(self):
        # `_builder_state()` reads the dropdown's `default` as None (it is not an ANSI_16 name), and
        # `builder_template` treats None as "no colour on this segment". The decode must land in the
        # SAME shape or a saved preset would regenerate differently from a live one.
        state = bashrc.override_state_from_str(self.GOOD)
        self.assertIsNone(state["dollar_color"])
        self.assertEqual(state["userhost_color"], "green")
        self.assertEqual(sorted(state), sorted(bashrc.OVERRIDE_STATE_KEYS))

    def test_a_saved_state_regenerates_the_identical_preset(self):
        """The safety-by-regeneration claim, pinned: config → state → Preset == builder → Preset."""
        state = self.state(userhost_color="bright white", path_color=None, colour=True)
        bools = {k: v for k, v in state.items() if isinstance(v, bool)}
        built = bashrc.Preset("twoline", bashrc.builder_label(**bools), bashrc.builder_template(**state))
        back = bashrc.override_state_from_str(bashrc.override_state_to_str(state))
        again = bashrc.Preset("twoline", bashrc.builder_label(**bools), bashrc.builder_template(**back))
        self.assertEqual(again, built, "a saved preset regenerated differently")
        self.assertTrue(bashrc.template_is_safe(built.template))

    def test_the_five_shipped_ids_are_the_only_keys_the_format_names(self):
        from nhsd import settings

        self.assertEqual([preset.id for preset in bashrc.PRESETS], list(settings.BASHRC_PRESET_IDS))
        self.assertEqual(list(bashrc.OVERRIDE_STATE_KEYS), list(settings.BASHRC_STATE_KEYS))
        self.assertEqual([name for name, _code in bashrc.ANSI_16],
                         list(settings.BASHRC_COLOUR_NAMES[1:]),
                         "the colour vocabulary the schema refuses against is the generator's own")
        self.assertEqual(settings.BASHRC_COLOUR_NAMES[0], bashrc.OVERRIDE_DEFAULT)

    def test_the_two_spellings_of_the_grammar_agree(self):
        """Drift pin (the `is_language_token` pattern): settings.py refuses exactly what the service
        decoder refuses, over the whole battery below — the schema cannot import this module, so the
        grammar is spelled twice and this test is what stops the two halves drifting apart."""
        from nhsd import settings

        for value in self.refusals() + [self.GOOD, bashrc.override_state_to_str(self.state())]:
            with self.subTest(value=value):
                config, warnings = settings.validate({"bashrc": {"overrides": {"plain": value}}})
                schema_kept = "plain" in config.bashrc.overrides
                decodes = bashrc.override_state_from_str(value) is not None
                self.assertEqual(schema_kept, decodes,
                                 f"schema and decoder disagree about {value!r}")
                if not decodes:
                    self.assertTrue(any(w.startswith("bashrc.overrides:") for w in warnings), warnings)

    # -- the strict refusals, one at a time ---------------------------------------------------------

    @classmethod
    def refusals(cls):
        head = "userhost=1;path=1;dollar=1;colour=1;userhost_color=green;path_color=blue;"
        return [
            "",                                    # empty
            "userhost=1",                          # one pair
            ";".join(f"userhost={n}" for n in range(7)),  # seven pairs, wrong names
            "userhost=1;path=1;dollar=1;colour=1;userhost_color=green;path_color=blue",  # six
            head + "dollar_color=default;extra=1",  # eight
            "path=1;userhost=1;dollar=1;colour=1;userhost_color=green;blue=1;dollar_color=default",
            head + "path_color=green;dollar_color=default",  # userhost_color missing / reordered
            "userhost=true;path=1;dollar=1;colour=1;userhost_color=green;path_color=blue;"
            "dollar_color=default",                # a flag spelled like a bool
            "userhost=2;path=1;dollar=1;colour=1;userhost_color=green;path_color=blue;"
            "dollar_color=default",                # a flag out of range
            "userhost=;path=1;dollar=1;colour=1;userhost_color=green;path_color=blue;"
            "dollar_color=default",                # a flag empty
            head + "userhost_color=Green;path_color=blue;dollar_color=default",   # wrong case
            head + "userhost_color=ansi_green;path_color=blue;dollar_color=default",  # CSS spelling
            head + "userhost_color=brightgreen;path_color=blue;dollar_color=default",  # space lost
            head + "userhost_color=gray;path_color=blue;dollar_color=default",     # not in the 16
            head + "userhost_color=green;path_color=blue;dollar_color=green ",     # trailing space
            head + "userhost_color=green;path_color=blue; dollar_color=default",   # leading space
            head + "userhost_color=green;path_color=blue;dollar_color=default=",   # stray '='
            head + "userhost_color=green;path_color=blue;dollar",                  # no '='
            head + "userhost_color=green;path_color=blue;dollar_color=$(id)",       # a command
            "userhost=1;path=1;dollar=1;colour=1;userhost_color=green;path_color=blue;dollar_color=de\x00fault",
            r"\w \$ ",                              # a raw PS1 template: not a state, never legal
            r"\[\e[0;32m\]\u@\h\[\e[0m\] \$ ",       # the shipped colour preset's template, verbatim
        ]

    def test_each_drop_shape_refuses_the_entry_alone(self):
        for value in self.refusals():
            with self.subTest(value=value):
                self.assertIsNone(bashrc.override_state_from_str(value),
                                  f"{value!r} decoded but must not")

    def test_a_non_string_value_is_refused_not_coerced(self):
        for value in (None, 5, True, {}, [], b"userhost=1"):
            with self.subTest(value=value):
                self.assertIsNone(bashrc.override_state_from_str(value))

    def test_encoder_refuses_a_state_that_is_not_the_builders_shape(self):
        for state in ({}, {"userhost": True}, self.state(userhost="yes"),
                      self.state(userhost=None), {"userhost": 1, "path": 1, "dollar": 1,
                                                  "colour": 1, "userhost_color": "green",
                                                  "path_color": "blue", "dollar_color": None},
                      None, "userhost=1"):
            with self.subTest(state=state):
                self.assertEqual(bashrc.override_state_to_str(state), "")

    def test_encoder_spells_an_unknown_colour_as_default(self):
        # `builder_template` ignores a name outside ANSI_16, so persisting it would CLAIM a colour
        # the generator drops; the encoder writes `default` and the round trip stays honest.
        text = bashrc.override_state_to_str(self.state(userhost_color="neon pink"))
        self.assertIn("userhost_color=default", text)
        self.assertEqual(bashrc.builder_template(**self.state(userhost_color="neon pink")),
                         bashrc.builder_template(**bashrc.override_state_from_str(text)))

    # -- the end of the line: a config value can never reach a planner as a template ----------------

    def test_a_hand_written_substitution_never_reaches_any_planner(self):
        """The chain, end to end: config text → `validate` → the map the app would load → every
        planner. A `$(...)` in a value is refused at the FIRST step; the marker file it names is
        proven never to exist, so nothing executed and nothing was planned from it."""
        from nhsd import settings

        marker = Path(tempfile.gettempdir()) / "nhsd-bm3-override-should-not-exist"
        self.assertFalse(marker.exists())
        hostile = (f"userhost=1;path=1;dollar=1;colour=1;userhost_color=$(touch {marker});"
                   f"path_color=blue;dollar_color=default")
        config, warnings = settings.validate({"bashrc": {"overrides": {
            "plain": hostile,
            "ghost": self.GOOD,
            "slim": r"PS1=$(rm -rf /)",
            "color": self.GOOD,
        }}})
        self.assertEqual(sorted(config.bashrc.overrides), ["color"],
                         f"only the one well-formed entry may survive: {warnings}")
        self.assertTrue(any("not a shipped preset id" in w and "'ghost'" in w for w in warnings),
                        warnings)
        self.assertTrue(any("userhost_color" in w for w in warnings), warnings)
        for preset_id, value in config.bashrc.overrides.items():
            state = bashrc.override_state_from_str(value)
            self.assertIsNotNone(state)
            template = bashrc.builder_template(**state)
            self.assertTrue(bashrc.template_is_safe(template), template)
            for plan in (bashrc.plan_apply("# u\n", preset_id,
                                           preset=bashrc.Preset(preset_id, "l", template)),
                         bashrc.plan_insert_block("# u\n", 0, where="after", preset_id=preset_id,
                                                  preset=bashrc.Preset(preset_id, "l", template))):
                self.assertTrue(plan.ok)
                self.assertNotIn("$(", plan.candidate)
                self.assertNotIn(str(marker), plan.candidate)
        self.assertFalse(marker.exists(), "a config value executed something")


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
