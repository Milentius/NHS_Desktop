# Security

> Verbatim split of `../architecture.md` — the original document, preserved unchanged AS OF THE
> 2026-10-07 ORIGINAL and authoritative for intent; later rulings and current-state corrections
> live in the map table in `architecture/README.md`. This file copies: §9 "Security".
> Cross-phase authoritative rules —
> do not move or summarize them.
> "§n" references point to numbered sections of the original; see `README.md` for the map.

## 9. Security

Runs as the user on a real Linux box with the user's full privileges. Nothing here is exotic; all of it is
where TUIs actually go wrong.

- **Subprocess execution:** `asyncio.create_subprocess_exec(*argv)` — never `shell=True`, never
  `os.system`, never string-concatenated commands. Manifest entries store `argv` lists. The one place a shell
  is legitimately required is the terminal app running the user's own `$SHELL`, and even then: build argv, do
  not interpolate user text into a `-c` string.
- **User-typed launch commands** (palette "run command…" — P3 delivers this as `ctrl+r` + `PromptScreen`
  rather than a palette entry, §3/§11): treat as the user executing their own commands —
  it is a feature, not an injection vuln, *provided* (a) it never runs as another user, (b) it is not reachable
  from untrusted data, and (c) the UI states plainly that it runs a shell. Separate it from app entries in the
  palette so nobody accidentally executes a string they thought was an app name.
- **Never elevate.** No `setuid`, no `sudo` in manifests, no password prompts. Host power actions
  (`systemctl poweroff`) go through systemd/loginctl and degrade to "permission denied, run this yourself"
  when polkit refuses — do not work around it.
- **Untrusted input paths:** filenames from disk, `os-release` text, process names, git output, pasted text
  (via terminal paste over SSH = arbitrary attacker-controlled string). Rules: no `eval`, no `exec`, and no
  object-constructing deserialiser anywhere — `json.loads` is the only structured reader and it cannot execute.
  Strip/escape control characters before display (a terminal-rendered ANSI sequence coming from a filename is a
  real attack on the *viewer's* terminal — sanitize with stdlib `unicodedata`/explicit filter and render via
  Rich markup-escaped strings, never raw markup), and never auto-execute anything that arrived as data.
- **Filesystem access:** the file manager runs with the user's rights and should *confine* destructive ops.
  Use `Path.resolve()` then `is_relative_to(root)` before delete/move/write; refuse symlinks that escape the
  root; refuse `/` and `$HOME` deletion outright without a distinct confirmation that names the path.
  Deletions go to a trash directory in the data dir (`~/.local/share/nhsd/trash`, §6) where practical rather
  than `rmtree`.
  - *Implemented in P4 as:* `util/paths.confine(target, root, protected=…)` → a `Confine` verdict
    (`requested`, `resolved`, `reason`), applied by `FileService.guard()` to **every** mutation — trash,
    rename, new folder, and the restore destination — and never to reads (browsing is not confined; §9
    confines *changes*). Two comparisons, not one: the written form against the written boundary (that is
    what refuses `..` traversal) and the resolved form against the resolved boundary (that is what refuses
    a link that leaves). Comparing only the resolved pair would make every entry of a symlinked `$HOME`
    look like an escape; comparing only the written pair would let a link out.
  - `files.root` is the boundary (default `$HOME`, must be absolute or it is ignored and warned about, the
    same §6 rule as the XDG variables) and the file manager *starts inside it*, so the path on screen is
    always a path the user may change. `files.trash_dir` overrides where the trash lives.
  - Deletion is `os.rename` into `trash/<timestamp-N>/` holding the item plus an `info.json` manifest
    (original path, name, kind, time). A directory is therefore moved as one link update and its subtree is
    never walked. Cross-filesystem (`EXDEV`) is a **refusal**, not a copy: the copy-then-delete fallback is
    the recursive delete this phase forbids. Purging removes files with `os.unlink` and *empty* directories
    with `os.rmdir`, and refuses a non-empty directory instead of recursing (§11 P4: "a directory deletion
    must not accidentally become an unrestricted recursive delete"). `tests/test_architecture.py` parses
    every module in `nhsd/` to prove no `shutil.rmtree`/`shutil.move`/`os.removedirs` exists.
  - Refusals are reported in the notification history through `DesktopContext.post_exit` (§5), before any
    confirm dialog opens — a confirm for an action that will be refused teaches the user to press `y`.
- **Configuration files:** `os.chmod(0o600)` on anything we write that could later contain credentials;
  `0o700` on the state dir. Config must never store secrets; if a feature wants a token, that is the trigger
  for `keyring` (§10), not a `config.json` key. Load-time: ignore/flag unknown keys (and `_`-prefixed note keys
  are skipped, not rejected), cap file size, and never follow
  a symlinked config file outside the config dir without a warning.
- **Path handling in services:** every `open()` on a user-supplied path is bounded by a size limit or
  streamed in chunks; reading `/proc/kcore`-like pseudo-files unbounded is an instant OOM. Set explicit
  caps in `files.py`.
- **Privileges and scope:** single-user, no daemon, no listening sockets. Devtools binds `127.0.0.1:8081`
  and is **dev-only** — ensure it is never started in the shipped path. Log file must be in the user's own
  cache dir with permissions that stop other users reading command history.
- **Logging hygiene:** log argv *as given*, never interpolated commands; redact obvious secret shapes
  (`--password`, `TOKEN=`); cap line length; rotate with a hard total byte budget (`logging.handlers.RotatingFileHandler`,
  e.g. 3 × 512 KiB) — log growth on a small SBC rootfs is a real operational failure. Never log to stdout:
  Textual owns it.
- **Auditability:** an `about → capabilities & security` panel listing what the desktop can touch (config
  paths, watched dirs, running children) is cheap and makes the trust model legible.

