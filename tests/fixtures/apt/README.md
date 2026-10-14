# P17 apt/dpkg fixtures

Captured on this box (Debian 13 trixie, aarch64) on 2026-10-11 with:

* `apt 3.0.3 (arm64)` — `apt-get` / `apt-cache`
* `dpkg-query 1.22.22 (arm64)`
* Python 3.13.5, run as the unprivileged user `milentius` (uid 1000)

The exact argv of every **real** capture is below. Files marked *synthetic* are hand-written
around the recorded shapes: they stand for inputs this box's package database does not happen to
contain (invalid UTF-8, control bytes, 4 KB fields, 4 000-row result sets), which is exactly what
§9's untrusted-output rules require a parser to survive. Nothing here is generated at test time —
the suite is deterministic and never reads the host's package state.

## Real captures

| File | Command (verbatim) | Exit |
|---|---|---|
| `installed_range.txt` | `dpkg-query --no-pager -W -f='${Package}\t${Version}\t${db:Status-Abbrev}\t${Architecture}\t${Section}\n' '[a-c]*'` | 0 |
| `dpkg_no_match.err` | `dpkg-query --no-pager -W -f=<same> 'zzzz-no-such-pattern*'` (stdout empty) | 1 |
| `upgradable_none.txt` | `apt-get --no-color --quiet --quiet --simulate upgrade` | 0 |
| `upgradable_plan.txt` | `apt-get --no-color --quiet --quiet --simulate install at-spi2-common=2.62.0-2~bpo13+1` | 0 |
| `plan_with_removals.txt` | `apt-get --no-color --quiet --quiet --simulate install libasound2-data=1.2.16.1-1~bpo13+1` — 25 real `Remv` lines plus the `Inst`/`Conf` pair | 0 |
| `plan_solver_error.txt` + `.err` | `apt-get --no-color --quiet --quiet --simulate install curl=8.21.0-2~bpo13+1` | 100 |
| `search_rows.txt` | `apt-cache search --names-only '[k][e][a]'` | 0 |
| `search_many_rows.txt` | `apt-cache search --names-only '[l][i][b]'` (the first 10 000 lines of a 30 038-line capture — a real large result set, bounded in the repo) | 0 |
| `detail_curl.txt` | `apt-cache show curl` | 0 |
| `detail_markup.txt` | `apt-cache show kea` (real `[meta]` in the summary — markup-looking *data*) | 0 |
| `detail_missing.err` | `apt-cache show zzz-no-such-package` (stdout empty) | 100 |
| `root_refusal.err` | `apt-get --yes install zzz-no-such-package-real` — **recorded once by hand, never by nhsd**: the proof that an unprivileged transaction is refused by apt itself before it downloads or unpacks anything | 100 |
| `action_refusal.err` | `apt install zzz-no-such-package-real` with stdin closed — the exact `stderr` the app's attempt receives (§9: `apt`, the human front-end, says "Error:" where `apt-get` says "E:") | 100 |

Why `upgradable_plan.txt` and `plan_with_removals.txt` are `install` simulations: this host is
fully upgraded, so `--simulate upgrade` legitimately produces `upgradable_none.txt` and no `Inst`
line exists to record. apt emits the *same* documented line grammar for both commands
(`apt-get(8)`: "Simulated runs print out a series of lines, each representing a dpkg operation:
configure (`Conf`), remove (`Remv`) or unpack (`Inst`)"), and asking for a backport version is the
read-only way to make apt print the real `Inst <name> [<current>] (<candidate> <Origin> [<arch>])`
shape, and even a `Remv`-bearing plan, without touching the package database.

## Synthetic

| File | Stands for |
|---|---|
| `installed_invalid_utf8.raw` | `\xff`, a truncated `\xc3` sequence, a lone continuation byte, a NUL — read with `read_bytes()` because the launcher decodes with `errors="replace"` |
| `installed_control_chars.txt` | CSI/OSC escapes, BEL, BS, CR, VT, NUL, and `[b]…[/b]`/`[xterm-256color]` markup-looking fields |
| `installed_long_fields.txt` | a 400-char name, a 900-char version, a 5 000-char section |
| `unexpected_headings.txt` | `apt list`'s "stable CLI interface" WARNING banner, translated `Listing…` headers, `Progress:` lines, a blank line, an indented row, a tab-only line, a dpkg error line mixed into stdout |
| `empty.txt` | a command that produced nothing at all |
