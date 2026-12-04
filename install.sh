#!/usr/bin/env bash

# install.sh — offline, per-user installer for NHS Desktop (nhsd).
# Plan of record: architecture/installer-plan.md (approved 2026-12-04; chunks C1-C4 delivered,
# C5/C6 deliberately refused here). Tests: tests/test_installer.py.
#
# What this is: a source tree (or vendor-embedded release tarball) -> private interpreter prefix
#   at ~/.local/share/nhsd, built exactly the way debian/rules builds /opt/nhsd: a venv created
#   with --without-pip plus the nine vendored wheels unpacked with python3 -m zipfile. Pure
#   bash + system python3 stdlib (+ tar/sed/awk/df/du from coreutils).
# What this never does: use the network; invoke the package manager or any fetch tool; elevate;
#   write to the system Python (PEP 668 is why this prefix exists); edit any shell rc; touch
#   debian/, the repo's .venv, or anything dpkg owns; delete the user's config/session/cache.
# The launcher hardening: the installed `nhsd` runs `python3 -P -E -m nhsd`, so neither the
#   current directory (debt 2.1: /usr/bin/nhsd run inside a checkout imports the checkout) nor a
#   stray PYTHONPATH can swap the code under the version report. See installer-plan.md D4.

set -Eeuo pipefail

# ---------------------------------------------------------------- constants (single sources) --

# The exact wheel set debian/rules MANIFESTs (debian/rules:35-43) — the closure textual==8.2.8 and
# rich==15.0.0 (pyproject.toml:17-18, the only declared deps) resolve to per
# debian/vendor-requirements.txt. A missing or extra wheel is a refusal, never an accident;
# tests/test_installer.py pins this list against debian/rules so the two offline routes cannot
# drift apart. If the pins move, debian/rules, debian/vendor-requirements.txt and this list move
# in the same commit.
MANIFEST=(
	textual-8.2.8-py3-none-any.whl
	rich-15.0.0-py3-none-any.whl
	platformdirs-4.12.2-py3-none-any.whl
	pygments-2.21.0-py3-none-any.whl
	markdown_it_py-4.2.0-py3-none-any.whl
	mdit_py_plugins-0.6.1-py3-none-any.whl
	linkify_it_py-2.2.0-py3-none-any.whl
	mdurl-0.1.2-py3-none-any.whl
	typing_extensions-4.16.0-py3-none-any.whl
)

# Expected dependency pins, asserted in the staged verify (pyproject.toml:17-18).
EXPECT_TEXTUAL="8.2.8"
EXPECT_RICH="15.0.0"

# Interpreter band this closure is verified against: pyproject.toml:10 (">=3.13") and
# debian/control:11 ("python3 (<< 3.14~)"). Beyond 3.13 the vendored wheels are unverified.
PY_BAND_LO=3
PY_BAND_HI=13
PY_BAND_CEIL=14

FREE_KB_FLOOR_DEFAULT=153600 # 150 MiB floor; NHSD_INSTALLER_MIN_FREE_KB overrides (test seam)
PAYLOAD_FACTOR=8             # unpacked + byte-compiled tree vs. the raw wheel/source payload

PROBE_DIR=""
STAGE=""
SWAPPED="no"
EXISTING_INSTALL="no"

# ------------------------------------------------------------------------ output & exit paths --

log() { printf '[NHSD-INSTALL] %s\n' "$1"; }

# Preflight refusal: prints the exact message, changes nothing (every check 1-8 runs before the
# first write outside the mktemp probe dir; the probe itself is removed by the EXIT trap).
die() {
	printf 'ERROR: %s\n' "$1" >&2
	exit 1
}

# Post-preflight (build/verify) failure: the staging tree is ours to delete; the live prefix is
# not touched before the swap, so a failure here leaves the machine exactly as it was found.
build_fail() {
	if [[ "$SWAPPED" != "yes" ]]; then
		[[ -n "$STAGE" && -d "$STAGE" ]] && rm -rf -- "$STAGE"
		printf 'ERROR: %s\n' "$1" >&2
		if [[ "$EXISTING_INSTALL" == "yes" ]]; then
			printf 'Live prefix untouched: %s\n' "$PREFIX" >&2
		else
			printf 'Nothing was installed; no prefix was created.\n' >&2
		fi
	else
		printf 'ERROR: %s (after the swap — the new prefix at %s is live)\n' "$1" "$PREFIX" >&2
	fi
	exit 1
}

cleanup() {
	[[ -n "$PROBE_DIR" && -d "$PROBE_DIR" ]] && rm -rf -- "$PROBE_DIR"
	true
}
trap cleanup EXIT
trap 'build_fail "unexpected installer failure near line $LINENO"' ERR

usage() {
	cat <<'USAGE'
Usage: install.sh [--prefix DIR] [--source DIR]

Installs NHS Desktop (nhsd) offline into a private interpreter prefix — the same venv-layout,
vendored-wheel shape the Debian package installs at /opt/nhsd, but per-user and unprivileged.
Never uses the network, never invokes a package manager, never elevates, never edits shell rc
files, never writes outside the install prefix and the two ~/.local/bin symlinks it owns.

  --prefix DIR   install prefix (default: ~/.local/share/nhsd). Refused if a system package
                 owns the path, if it lies inside the source tree, or if an existing DIR was
                 not created by this installer (no INSTALL-INFO marker).
  --source DIR   source tree to install from (default: the directory holding this script).
                 Must contain nhsd/ and the vendored wheels under debian/vendor/.

Recognised but NOT implemented in this version (queued in architecture/installer-plan.md):
  --with-syntax DIR   offline tree-sitter wheel set for IDE highlighting (chunk C5); until it
                      lands the IDE opens plain text — the designed degradation.
  --uninstall         remove this install (chunk C6); until then, delete the prefix and the
                      ~/.local/bin/nhsd and ~/.local/bin/nhsd-tmux symlinks by hand. Nothing
                      under ~/.config, ~/.local/state or ~/.cache is removed either way.

Diagnostic/test seams (environment variables):
  NHSD_INSTALLER_MIN_FREE_KB          free-space floor for the disk preflight
  NHSD_INSTALLER_SIMULATE_FAILURE=S   fail after build stage S (venv|unpack|copy|compile|
                                      launchers|verify); staging is removed, live prefix kept
USAGE
}

# -------------------------------------------------------------------------------- arg parsing --

: "${HOME:?HOME must be set to install nhsd for this user}"
PREFIX="$HOME/.local/share/nhsd"
SOURCE=""

while [[ $# -gt 0 ]]; do
	case "$1" in
	--prefix)
		[[ $# -ge 2 ]] || die "the $1 flag needs a value. Nothing was changed."
		PREFIX="$2"
		shift 2
		;;
	--source)
		[[ $# -ge 2 ]] || die "the $1 flag needs a value. Nothing was changed."
		SOURCE="$2"
		shift 2
		;;
	--with-syntax)
		# Amendment 1 (owner, 2026-12-04): recognised and refused, never parsed-and-ignored.
		die "the --with-syntax flag is recognised but not implemented in this version (queued as chunk C5: architecture/installer-plan.md). The core install runs without it — the IDE opens plain text, the designed degradation. Nothing was changed."
		;;
	--uninstall)
		die "the --uninstall flag is recognised but not implemented in this version (queued as chunk C6: architecture/installer-plan.md). Until then remove the prefix and the ~/.local/bin/nhsd symlinks by hand; user config and session state are never affected. Nothing was changed."
		;;
	-h | --help)
		usage
		exit 0
		;;
	*)
		printf 'Unknown option: %s\n' "$1" >&2
		usage >&2
		exit 1
		;;
	esac
done

# (1) system python3 present — FIRST, before any path resolution: this gate is what a bare or
# exotic PATH trips, and nothing else in this script may call an external tool before it.
PYTHON3="$(command -v python3 || true)"
if [[ -z "$PYTHON3" ]]; then
	die "no python3 on PATH. This installer needs the Debian system Python 3. Install it first (Debian: sudo apt install python3). Nothing was changed."
fi

[[ -n "$SOURCE" ]] || SOURCE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
[[ "$PREFIX" == /* ]] || PREFIX="$PWD/$PREFIX"
PREFIX="$(realpath -m -- "$PREFIX")"
SOURCE="$(realpath -- "$SOURCE")"
STAGE="$PREFIX.build"
OLDER="$PREFIX.old"

# ------------------------------------------------------------- preflight (D6: read-only gates) --

# (2) interpreter band: 3.13 only — pyproject's floor plus the deb's ceiling; beyond that the
#     vendored closure has never been run.
PYV="$("$PYTHON3" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || echo unknown)"
if ! "$PYTHON3" -c "import sys; raise SystemExit(0 if ($PY_BAND_LO, $PY_BAND_HI) <= sys.version_info[:2] < ($PY_BAND_LO, $PY_BAND_CEIL) else 1)" 2>/dev/null; then
	die "python3 $PYV found; nhsd is pinned to python 3.13 (pyproject requires-python >=3.13, debian/control pins python3 <<3.14). The vendored closure is unverified beyond 3.13. Nothing was changed."
fi

# (3) venv genuinely usable on this interpreter — the real check for the bare-board unknown
#     (installer-plan.md, known-unknowns 1), whatever package mechanism is missing underneath.
PROBE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/nhsd-install-probe.XXXXXX")"
if ! "$PYTHON3" -m venv --without-pip "$PROBE_DIR/venv-probe" >/dev/null 2>&1; then
	die "'python3 -m venv --without-pip' failed on this interpreter. On Debian the venv module lives in python3-venv: sudo apt install python3-venv, then re-run. This installer will not run apt for you. Nothing was changed."
fi

# (4) source tree shape
[[ -f "$SOURCE/nhsd/__init__.py" ]] || die "'$SOURCE' is not an nhsd source tree (missing nhsd/__init__.py). Nothing was changed."
[[ -f "$SOURCE/nhsd/__main__.py" ]] || die "'$SOURCE' is not an nhsd source tree (missing nhsd/__main__.py). Nothing was changed."
[[ -d "$SOURCE/debian/vendor" ]] || die "'$SOURCE' is not an nhsd source tree (missing debian/vendor — the vendored wheel closure). Nothing was changed."

# (5) wheel closure exact: the MANIFEST present in full, nothing else (the debian/rules:56-62
#     build-guard discipline, ported).
missing=""
for w in "${MANIFEST[@]}"; do
	if [[ ! -f "$SOURCE/debian/vendor/$w" ]]; then missing+=" $w"; fi
done
if [[ -n "$missing" ]]; then
	die "vendored wheel closure incomplete — missing:${missing}. Re-fetch once (.venv/bin/python -m pip download -r debian/vendor-requirements.txt -d debian/vendor) or use a release tarball that ships debian/vendor. Nothing was changed."
fi
extra=""
shopt -s nullglob
for f in "$SOURCE/debian/vendor/"*.whl; do
	b="${f##*/}"
	found="no"
	for w in "${MANIFEST[@]}"; do
		if [[ "$b" == "$w" ]]; then found="yes"; break; fi
	done
	if [[ "$found" != "yes" ]]; then extra+=" $b"; fi
done
shopt -u nullglob
if [[ -n "$extra" ]]; then
	die "vendored wheel closure carries unexpected wheels:${extra}. Refusing rather than installing an unverified set. Nothing was changed."
fi

# (6) target sanity — coexistence is a hard rule, not a prompt.
if [[ "$PREFIX/" == "$SOURCE/"* ]]; then
	die "--prefix $PREFIX is inside the source tree $SOURCE; a nested install recreates the sys.path shadowing this design exists to prevent. Nothing was changed."
fi
if command -v dpkg >/dev/null 2>&1; then
	if dpkg -S "$PREFIX" 2>/dev/null | sed 's/^[^:]*: //' | grep -Fxq "$PREFIX"; then
		die "$PREFIX is owned by a dpkg package — the .deb route owns that path; manage it with the system package manager, never from here. Nothing was changed."
	fi
fi
case "$PREFIX" in
/usr | /usr/* | /etc | /etc/* | /var | /var/* | /opt | /opt/* | /bin | /bin/* | /sbin | /sbin/* | /boot | /boot/* | /lib | /lib/*)
	die "refusing to install into the system tree ($PREFIX); this installer is unprivileged by design (the .deb owns /opt/nhsd). Choose a prefix under your home directory. Nothing was changed."
	;;
esac
if [[ -e "$STAGE" ]]; then
	die "$STAGE already exists — it is this installer's staging directory, likely left by an interrupted run. Remove it and re-run. Nothing was changed."
fi
if [[ -e "$PREFIX" ]]; then
	[[ -f "$PREFIX/INSTALL-INFO" ]] || die "$PREFIX already exists and was not created by this installer (no INSTALL-INFO marker). Refusing to overwrite unknown content: choose another --prefix, or remove that directory yourself. Nothing was changed."
	EXISTING_INSTALL="yes"
fi
if [[ -e "$OLDER" ]]; then
	[[ -f "$OLDER/INSTALL-INFO" ]] || die "$OLDER already exists and was not created by this installer (no INSTALL-INFO marker). Refusing to touch unknown content. Nothing was changed."
fi
PARENT="$(dirname -- "$PREFIX")"
probe_parent="$PARENT"
while [[ ! -d "$probe_parent" ]]; do probe_parent="$(dirname -- "$probe_parent")"; done
[[ -w "$probe_parent" ]] || die "cannot create $PREFIX: $probe_parent is not writable, and this installer never elevates. Nothing was changed."

# (7) disk space: payload-derived need against a floor, both numbers named on refusal.
payload_kb="$(du -sk "$SOURCE/nhsd" "$SOURCE/debian/vendor" | awk '{s+=$1} END{print s+0}')"
need_kb=$((payload_kb * PAYLOAD_FACTOR))
floor_kb="${NHSD_INSTALLER_MIN_FREE_KB:-$FREE_KB_FLOOR_DEFAULT}"
if [[ ! "$floor_kb" =~ ^[0-9]+$ ]]; then die "NHSD_INSTALLER_MIN_FREE_KB must be a whole number of KiB. Nothing was changed."; fi
if ((need_kb < floor_kb)); then need_kb=$floor_kb; fi
avail_kb="$(df -Pk "$probe_parent" | awk 'NR==2 {print $4}')"
if ((avail_kb < need_kb)); then
	die "insufficient space on the filesystem holding $PREFIX: need ${need_kb} KiB, have ${avail_kb} KiB. Nothing was changed."
fi

# (8) architecture: recorded, never a refusal for the pure-Python core (debian/control is
#     Architecture: all and every MANIFEST wheel is py3-none-any). Becomes load-bearing with C5.
ARCH="$(uname -m)"

log "preflight passed — python3 $("$PYTHON3" -V 2>&1), arch $ARCH, source $SOURCE"
log "target $PREFIX (staging $STAGE)"

# ------------------------------------------------------------------------ staging build (C2) --
# Every write below lands inside $STAGE until the swap; $PREFIX is not touched before verify
# passes. The recipe mirrors debian/rules override_dh_auto_install step for step.

mkdir -p -- "$PARENT"
"$PYTHON3" -m venv --without-pip "$STAGE" \
	|| build_fail "venv creation failed on the staging tree."
[[ -d "$STAGE/lib/python$PYV/site-packages" ]] \
	|| build_fail "staged venv has an unexpected layout (lib/python$PYV/site-packages missing)."
# parity with debian/rules:73-74: an activate script has no purpose in a private runtime prefix.
rm -f -- "$STAGE"/bin/activate "$STAGE"/bin/activate.csh "$STAGE"/bin/activate.fish \
	"$STAGE"/bin/activate.ps1 "$STAGE"/bin/Activate.ps1 "$STAGE"/bin/activate.bat \
	"$STAGE"/bin/pydoc* "$STAGE"/.gitignore
rm -rf -- "$STAGE"/include
SITE="$STAGE/lib/python$PYV/site-packages"
maybe_fail() {
	if [[ "${NHSD_INSTALLER_SIMULATE_FAILURE:-}" == "$1" ]]; then
		build_fail "simulated failure at build stage '$1' (NHSD_INSTALLER_SIMULATE_FAILURE)."
	fi
}
maybe_fail venv

log "unpacking the vendored closure (${#MANIFEST[@]} wheels)"
for w in "${MANIFEST[@]}"; do
	"$PYTHON3" -m zipfile -e "$SOURCE/debian/vendor/$w" "$SITE/" \
		|| build_fail "failed to unpack $w into the staged prefix."
done
maybe_fail unpack

log "staging the nhsd package"
tar --exclude=__pycache__ -cf - -C "$SOURCE" nhsd | tar -xf - -C "$SITE/" \
	|| build_fail "failed to copy the nhsd package into the staged prefix."
maybe_fail copy

# Byte-compile recording the *final* prefix, so tracebacks never show the staging ghost
# (debian/rules:77-79 reasoning, ported).
"$PYTHON3" -m compileall -q -s "$STAGE" -p "$PREFIX" "$SITE" \
	|| build_fail "byte-compilation of the staged tree failed."
maybe_fail compile

# INSTALL-INFO: this installer's ownership marker (D6/6 refuses targets without it) and the
# provenance record. __version__ comes from nhsd/__init__.py — the single source
# (architecture/versioning.md "The single source"); the version is never restated here.
VER="$(sed -n 's/^__version__ = "\([^"]*\)"$/\1/p' "$SOURCE/nhsd/__init__.py" | head -1)"
[[ -n "$VER" ]] || build_fail "could not read __version__ from $SOURCE/nhsd/__init__.py."
COMMIT="unknown"
if [[ -f "$SOURCE/.git/HEAD" ]]; then
	head_ref="$(cat -- "$SOURCE/.git/HEAD" 2>/dev/null || echo)"
	case "$head_ref" in
	ref:*)
		ref="${head_ref#ref: }"
		if [[ -f "$SOURCE/.git/$ref" ]]; then
			COMMIT="$(cut -c1-7 -- "$SOURCE/.git/$ref" 2>/dev/null | head -1)"
		elif [[ -f "$SOURCE/.git/packed-refs" ]]; then
			COMMIT="$(awk -v r="$ref" '$2==r {print substr($1,1,7)}' "$SOURCE/.git/packed-refs" | head -1)"
		fi
		;;
	esac
	[[ -n "$COMMIT" ]] || COMMIT="unknown"
fi
cat >"$STAGE/INSTALL-INFO" <<INFO
# nhsd install record — written by install.sh; its presence marks a prefix this installer owns.
# schema=1  (plan: architecture/installer-plan.md)
installer_schema=1
version=$VER
source=$SOURCE
source_commit=$COMMIT
installed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)
arch=$ARCH
python=$("$PYTHON3" -V 2>&1)
prefix=$PREFIX
wheels=${MANIFEST[*]}
INFO

write_launcher() {
	# $1 = command name, $2 = module. Absolute prefix compiled in (the debian/bin/nhsd idiom) and
	# the -P -E guard — the installer-plan.md D4 decision: -P kills the cwd shadowing (debt 2.1),
	# -E kills PYTHONPATH/PYTHONHOME as well, accepting that interpreter-level env settings like
	# PYTHONUTF8 are ignored (nhsd reads none of them — measured 2026-12-04; the dev route via
	# ./start_nhsd.sh stays the escape hatch).
	cat >"$STAGE/bin/$1" <<LAUNCHER
#!/bin/sh
# $1 — installed by nhsd install.sh into $PREFIX on $(date -u +%Y-%m-%dT%H:%M:%SZ).
# -P keeps the current directory off sys.path (debt 2.1); -E keeps PYTHONPATH out too.
# The dev route is ./start_nhsd.sh in the source tree — it runs the tree, not this install.
exec "$PREFIX/bin/python3" -P -E -m $2 "\$@"
LAUNCHER
	chmod 0755 -- "$STAGE/bin/$1"
}
write_launcher nhsd nhsd
write_launcher nhsd-tmux nhsd.tmux_wrapper
maybe_fail launchers

# ----------------------------------------------------------------- staged verify (D5, gate G3) --
# All runs use the *staged* interpreter from neutral cwds; nothing is trusted from the tree that
# was merely unpacked. The import probe runs from $SOURCE on purpose: with -P -E it must still
# resolve inside the staging tree — the anti-shadowing property proven before any swap exists.
verify_out="$( { cd / && "$STAGE/bin/python3" -P -E -m nhsd --version; } 2>&1 )" \
	|| build_fail "staged nhsd --version exited non-zero:
$verify_out"
if ! printf '%s' "$verify_out" | grep -qxF "nhsd $VER"; then
	build_fail "staged verify: expected 'nhsd $VER', got:
$verify_out"
fi
if ! printf '%s' "$verify_out" | grep -qxF "textual $EXPECT_TEXTUAL"; then
	build_fail "staged verify: expected 'textual $EXPECT_TEXTUAL', got:
$verify_out"
fi
if ! printf '%s' "$verify_out" | grep -qxF "rich $EXPECT_RICH"; then
	build_fail "staged verify: expected 'rich $EXPECT_RICH', got:
$verify_out"
fi
resolved="$( { cd "$SOURCE" && "$STAGE/bin/python3" -P -E -c 'import nhsd; print(nhsd.__file__)'; } 2>/dev/null )" \
	|| build_fail "staged verify: importing nhsd through the launch interpreter flags failed."
case "$resolved" in
"$STAGE"/*) ;;
*) build_fail "staged verify: nhsd resolved outside the staging tree ($resolved) — refusing to swap." ;;
esac
log "staged verify passed: nhsd $VER (textual $EXPECT_TEXTUAL, rich $EXPECT_RICH) → $resolved"
maybe_fail verify

# ------------------------------------------------------------------------------ swap (C3, D5) --
[[ "$STAGE" == "$PREFIX.build" && -d "$STAGE" ]] \
	|| build_fail "internal check failed: staging tree is not at $STAGE — aborting before any write."
if [[ -e "$PREFIX" ]]; then
	# Rotation keeps exactly one rollback slot; $OLDER was marker-verified above, so this rm can
	# only ever delete a previous install of ours.
	if [[ -e "$OLDER" ]]; then rm -rf -- "$OLDER"; fi
	mv -- "$PREFIX" "$OLDER"
fi
mv -- "$STAGE" "$PREFIX"
SWAPPED="yes"
INSTALLED_SITE="$PREFIX/lib/python$PYV/site-packages"
log "installed to $PREFIX"

# ------------------------------------------------------------------- launcher symlinks (C3/D4) --
link_warnings=""
BINHOME="$HOME/.local/bin"
if mkdir -p -- "$BINHOME" 2>/dev/null; then
	for n in nhsd nhsd-tmux; do
		slot="$BINHOME/$n"
		target="$PREFIX/bin/$n"
		if [[ -L "$slot" ]]; then
			cur="$(readlink -- "$slot")"
			if [[ "$cur" == "$target" ]]; then
				continue # already ours
			elif [[ "$cur" == "$OLDER/bin/$n" || "$cur" == "$PREFIX".*/bin/$n ]]; then
				ln -sfn -- "$target" "$slot" # ours from a previous prefix/rollback rotation
			else
				link_warnings+="  ~ $slot is a symlink to $cur — left in place; this installer never clobbers foreign links.\n"
			fi
		elif [[ -e "$slot" ]]; then
			link_warnings+="  ~ $slot exists and is not this installer's link — left in place.\n"
		else
			ln -s -- "$target" "$slot" \
				|| link_warnings+="  ~ could not create $slot — run \"$target\" directly.\n"
		fi
	done
else
	link_warnings+="  ~ could not create $BINHOME — run the launchers by full path: $PREFIX/bin/nhsd\n"
fi

# ------------------------------------------------------------------- environment survey (C4) --
# Every version measured below is measured from a neutral directory (/tmp), never the source
# tree — a shadowed measurement would make the report lie, which is the bug this whole design
# exists to kill.
dpkg_line="none detected"
if command -v dpkg >/dev/null 2>&1; then
	dpkg_ver="$(dpkg -l nhsd 2>/dev/null | awk '$2=="nhsd" && $1 ~ /^ii/ {print $3; exit}')" || dpkg_ver=""
	if [[ -n "$dpkg_ver" ]]; then
		dpkg_probe="$( (cd /tmp && /usr/bin/nhsd --version 2>/dev/null | head -1) )" || dpkg_probe=""
		dpkg_line="nhsd $dpkg_ver at /usr/bin/nhsd (measured from /tmp: '${dpkg_probe:-no --version output}'). Untouched by this installer; remove/manage it through the system package manager. Caution: from inside a checkout that launcher silently runs the checkout (recorded debt 2.1) — the launcher above does not, by -P -E."
	fi
fi
login_res="$( (timeout 15 bash -lc 'type -a nhsd' </dev/null 2>/dev/null) || true)"
if [[ -n "$login_res" ]]; then
	first_res="$(printf '%s' "$login_res" | awk 'NR==1{print $NF}')"
	path_line="login shell resolves nhsd to: $first_res"
	case "$first_res" in
	"$PREFIX"/*) path_line+="   — exactly this install." ;;
	*) path_line+="
   — NOT this install; it shadows $BINHOME/nhsd on PATH. Run \"$PREFIX/bin/nhsd\" directly, or
     reorder your PATH yourself (this installer never edits shell files)." ;;
	esac
else
	path_line="'nhsd' is not on PATH in a login shell yet. Add this to your own shell profile
   (this installer will not edit it for you):  export PATH=\"\$HOME/.local/bin:\$PATH\"
   Until then, run:  $PREFIX/bin/nhsd"
fi
tmux_state="absent — nhsd-tmux needs tmux (installing it is the admin's decision; this tool never runs a package manager)"
if command -v tmux >/dev/null 2>&1; then tmux_state="present at $(command -v tmux)"; fi
hunspell_state="absent — the editor shows no squiggles, the designed degradation (Recommends: hunspell + a hunspell-en-* dictionary; installing them is the admin's decision)"
if command -v hunspell >/dev/null 2>&1; then
	dics="$( { ls -1 /usr/share/hunspell/*.dic /usr/share/myspell/*.dic 2>/dev/null || true; } | wc -l | tr -d ' ')"
	hunspell_state="present at $(command -v hunspell), $dics system dictionary/dictionaries discovered"
fi
syntax_state="not installed — the core closure is pure-Python only; --with-syntax is queued (C5). The IDE opens plain text until then, exactly as designed (pyproject's optional syntax extra)."
if ls -d "$INSTALLED_SITE"/tree_sitter* >/dev/null 2>&1; then
	syntax_state="installed in this prefix (a later-version path — not producible by this build)"
fi
rollback_line=""
if [[ "$EXISTING_INSTALL" == "yes" ]]; then
	rollback_line="  Rollback one step:   mv \"$OLDER\" \"$PREFIX\"      (the symlinks keep working — same prefix path)"
fi
link_block=""
if [[ -n "$link_warnings" ]]; then
	link_block="   symlink notes:
$(printf '%b' "$link_warnings")"
fi
run_now="$( { cd / && "$PREFIX/bin/nhsd" --version; } 2>/dev/null | head -1)" || run_now=""
installed_file="$( { cd "$SOURCE" && "$PREFIX/bin/python3" -P -E -c 'import nhsd; print(nhsd.__file__)'; } 2>/dev/null)" || installed_file=""
if [[ -z "$installed_file" ]]; then installed_file="$INSTALLED_SITE/nhsd/__init__.py (unmeasured)"; fi

# --------------------------------------------------------------------------- canonical report --
cat <<REPORT
============================================================
 NHSD installed — the one canonical answer

   version    $run_now  (plus textual $EXPECT_TEXTUAL / rich $EXPECT_RICH)
   prefix     $PREFIX
   code       $installed_file
   launcher   $PREFIX/bin/nhsd   and   $PREFIX/bin/nhsd-tmux
   symlinks   $BINHOME/nhsd , $BINHOME/nhsd-tmux   (only created when the slot was free)

   Launch it:  nhsd
   Prove it:   nhsd --version   from ANY directory — including this source tree. The launcher
               runs the prefix interpreter with -P -E, so neither the current directory nor
               PYTHONPATH can swap the code underneath that answer (debt 2.1 cannot bite here).

 On this box (detected, never modified):
   $path_line
   dpkg copy:  $dpkg_line
   dev checkout: $SOURCE — run it with ./start_nhsd.sh; it executes the tree through its own
               .venv, not this install.
   tmux:       $tmux_state
   hunspell:   $hunspell_state
   syntax:     $syntax_state
$link_block
 For later:
   Upgrade:    re-run install.sh (fully offline, same flags). The previous copy is kept.
$rollback_line
   Uninstall:  --uninstall is queued (C6). By hand: remove $PREFIX and the two $BINHOME
               symlinks. Nothing you configured is ever removed by install or upgrade:
               ~/.config/nhsd, ~/.local/state/nhsd and ~/.cache/nhsd belong to you.
============================================================
REPORT
log "done."
