# Future expansion — deliberately postponed

> Verbatim split of `../architecture.md` — the original document, preserved unchanged AS OF THE
> 2026-10-07 ORIGINAL and authoritative for intent; later rulings and current-state corrections
> live in the map table in `architecture/README.md`. This file copies: §13 "Future expansion —
> deliberately postponed",
> including the anti-goals.
> "§n" references point to numbered sections of the original; see `README.md` for the map.

## 13. Future expansion — deliberately postponed

Hold these until the architecture is stable (post-P7) and each is justified by a stated need:

- **Real terminal emulator** (full xterm compliance, 24-bit colour passthrough, sixel, OSC 52 clipboard) —
  a project in itself, not a feature. Only the 5a suspend path before then.
- **Tiling layout mode** (auto-arrange windows, splits, ratio adjust) — natural next step *after* free
  floating works, and only then, because tiling changes the geometry model everywhere.
- **Multiple physical monitors** — there is no framebuffer here; would require leaving the terminal model,
  i.e. becoming a different application. Do not design for it.
- **Compositor-like effects** (transparency, blur, drop shadows, animations) — expensive over SSH, invisible
  on many terminals.
- **Plugin system with entry points / third-party apps / app store** — the registry list is the plugin
  system until a real third party exists.
- **Server/client split, multi-session, web front-end** (a `web_driver` exists in Textual — resist; that is a
  remote-access product decision, not an architecture improvement).
- **Notification daemon / DBus integration**, **clipboard manager**, **global search index** (`sqlite3` FTS),
  **package management**, **power management**. **Lock screen is out of scope by decision, not by deferral**:
  `nhsd` does not own authentication (§7), and an in-TUI lock screen would either be theatre (the terminal is
  already readable by anyone with the tty) or drag credential handling into the shell. If it is ever wanted, it
  reopens decision #4 first.
- **Accessibility framework beyond Textual's own**, **i18n of the whole UI** (`gettext` structure can be
  laid down cheaply early, translations later — do the extraction plumbing, not the 12 languages).
- **Theming marketplace, per-app CSS, wallpaper/ASCII-art background** — cosmetic, post-stability.
- **Async I/O library, image library, HTTP client** — see §10: none earned their place yet.

### Anti-goals (never)
Not an X11/Wayland replacement; not a kernel/init/shell/SSH replacement; not a browser-based remote desktop;
not a general-purpose TUI framework or widget library; not a microservice suite. One process, one user,
one terminal, two dependencies, one `.venv`.

