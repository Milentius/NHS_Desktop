# Versioning & release channels

> **New topic file (2026-12-02) — not a split of the original `architecture.md`.** It records the
> release scheme adopted with 0.1.0; the delivered note with measurements lives in
> `development-notes.md` (2026-12-02). Rules here bind future phases and releases; the numbered
> files 00–23 are untouched by it, per the split-file rule.

## The channels

| Channel | What lands there | Version form | Tags |
|---|---|---|---|
| `main` | **proven** work only — every change reached `main` after its gate ran | `X.Y.Z` | annotated `vX.Y.Z`, one per release, on both remotes |
| `testing` | builder work-in-progress; accepted-but-unproven changes land here first | `X.Y.Z~alpha.N` (dpkg/`__version__`), tag `vX.Y.Z-alpha.N` (SemVer) | **not** release tags |

- **Debug is not a channel.** It is the `--debug` flag (§14 confirmed) on the same code — no
  debug branch, no debug version string, no debug build.
- `start_nhsd.sh --testing` (dev script) exports `NHSD_TESTING=1`; as of 2026-12-02 **nothing in
  `nhsd/` reads it**, and the script forwards its own flags to the four-flag CLI, so `--testing`
  currently aborts startup with `unrecognized arguments`. Recorded as a fact, not a fix — wiring
  or removing it needs its own decision.

## The single source

`nhsd/__init__.py::__version__` is the hand-edited Python truth; `debian/changelog`'s top entry is
the hand-edited dpkg truth. Everything else derives:

- `pyproject.toml` declares `dynamic = ["version"]` with `attr = "nhsd.__version__"` — **no literal
  version lives there**, and a guard test refuses one.
- Runtime reads go through the module attribute (`--version`, the top-bar identity, About).
  `importlib.metadata.version("nhsd")` is *not* the runtime source: the development tree has no
  installed `nhsd` distribution (metadata raises `PackageNotFoundError` there — measured,
  2026-12-02); it only exists on installed/packaged runs.
- Consistency is enforced by tests, not tooling: `tests/test_packaging.py` pins changelog ==
  `__version__`; `tests/test_version.py` pins SemVer validity, dpkg-version validity, the
  `--version` output, the no-second-literal rule, and the ordering rule below.

**No release tooling.** `setuptools-scm` / `bump2version` / `tbump` are refused under §10's
two-package policy: they are new build-time dependencies bought to replace a guard test that costs
nothing. A derived-from-git version would also silently *unpin* releases (a tag moved is a version
changed), which is the opposite of what `main` = proven means.

## The pre-release naming rule (verified 2026-12-02)

dpkg reads the first `-` as the upstream/revision separator, so **`0.2.0-alpha.1` orders ABOVE
`0.2.0`** — a "pre-release" that dpkg would consider newer than the release is unusable. The tilde
sorts below everything, even below the empty revision:

```
dpkg --compare-versions 0.2.0-alpha.1 lt 0.2.0   # NO  — hyphen form refused
dpkg --compare-versions 0.2.0 lt 0.2.0-alpha.1   # YES — that's the failure mode, demonstrated
dpkg --compare-versions 0.2.0~alpha.1 lt 0.2.0   # YES — tilde form adopted
dpkg --compare-versions 0.2.0~alpha.1 lt 0.2.0~beta.1   # YES — series orders too
```

The rule, machine-checked by `tests/test_version.PreReleaseOrderingRuleTest`:

- **Debian version and `__version__`** use `X.Y.Z~alpha.N` / `~beta.N` / `~rc.N` for pre-releases.
- **Git tags** stay canonical SemVer: `vX.Y.Z-alpha.N`. The mapping is one substitution
  (`-alpha.` ↔ `~alpha.`); both spaces agree on plain releases (`X.Y.Z`), which is all `main`
  tags.
- `3.0 (native)` source: this project ships native packages, where the version carries no
  `-revision` at all — a further reason the hyphen form is not available here.

## Bumping

1. Edit `nhsd/__version__`.
2. Add the top `debian/changelog` entry (distribution `unstable`, urgency per risk) — content
   claims must be delivered-and-tested facts, never doc-record aspirations.
3. `make test` — `test_packaging` + `test_version` catch every half-bump.
4. Release: annotated `vX.Y.Z` on the `main` commit; push the commit and the tag to **both**
   remotes (`origin` GitHub, `gitea`), then create the release on each with the freshly built
   `.deb` attached.

## Release history

| Version | Date | Notes |
|---|---|---|
| 0.1.0 | 2026-12-02 | First versioned release: P0–P23 roadmap plus the post-P23 enhancements on main (start menu, layout refactor, NHS IDE, tiles, workspace switcher + ANSI-16 colours, derived key-help, spellcheck, local-Ollama AI chat); version/channel scheme established. |
| 0.0.0 | 2026-10-13 | Placeholder pre-versioning version from P22; artifacts on the box (`/usr/bin/nhsd`, the installed .deb) still carry it until rebuilt. |
