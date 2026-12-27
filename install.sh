#!/usr/bin/env bash

# install.sh — offline, per-user installer for NHS Desktop (nhsd).
# Plan of record: architecture/installer-plan.md (approved 2026-12-04; chunks C1-C7 delivered
# 2026-12-04: offline install/upgrade, --with-syntax, --uninstall, dress-rehearsal gates).
# Tests: tests/test_installer.py.
#
# What this is: a source tree (or vendor-embedded release tarball) -> private interpreter prefix
#   at ~/.local/share/nhsd, built exactly the way debian/rules builds /opt/nhsd: a venv created
#   with --without-pip plus the nine vendored wheels unpacked with python3 -m zipfile. Pure
#   bash + system python3 stdlib (+ tar/sed/awk/df/du from coreutils).
# What this never does: use the network; invoke the package manager or any fetch tool; elevate;
#   write to the system Python (PEP 668 is why this prefix exists); edit any shell rc; touch
#   debian/, the repo's .venv, or anything dpkg owns; delete the user's config/session/cache.
# The optional pre-install step (P2, 2026-12-10; restyled and given a real decision by W2, 2026-12-27):
#   an interactive run offers tools/wizard.py, a stdlib-only curses wizard that may write ONE file — the
#   pending preset batch in the state root. This script never reads or writes that directory itself
#   (installer-plan.md D7, amended narrowly for this step in architecture/README.md's later-rulings
#   table); --defaults, or any run without a terminal on both stdin and stdout, skips the wizard with
#   one line and installs exactly as before. What W2 changed: cancelling the wizard exits 10 and ABORTS
#   the install here (nothing installed, exit 0), and a terminal too small for the dialog is asked in
#   plain text — install anyway, or cancel — before curses is ever called.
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

# The optional textual[syntax]==8.2.8 extra (pyproject.toml:33-34) is exactly these 16 binary
# tree-sitter wheels per Textual 8.2.8's own metadata (measured from the installed dist-info,
# 2026-12-04). They are cp3XX/arch-specific and NOT part of the core closure: never add them to
# MANIFEST, debian/vendor or any pin-drift guard. --with-syntax consumes a user-supplied wheel
# directory (produced offline elsewhere: pip download "textual[syntax]==8.2.8" -d WHEELDIR).
SYNTAX_NAMES=(
	tree_sitter
	tree_sitter_bash
	tree_sitter_css
	tree_sitter_go
	tree_sitter_html
	tree_sitter_java
	tree_sitter_javascript
	tree_sitter_json
	tree_sitter_markdown
	tree_sitter_python
	tree_sitter_regex
	tree_sitter_rust
	tree_sitter_sql
	tree_sitter_toml
	tree_sitter_xml
	tree_sitter_yaml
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
MODE="install"
DEFAULTS="no" # P2: --defaults skips the pre-install configuration wizard (see the wizard step)
SYNTAX_DIR=""
SYNTAX_OK_FILES=()
SYNTAX_MODULES=()
CORE_SKIPPED=0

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

# Uninstall (C6, delivered 2026-12-04). Owner amendment: keys OFF THE INSTALL-INFO MARKER at
# the given --prefix, never guesses, never hunts for "the" install elsewhere. Removes only: the
# marked prefix, a marked .old / stale marked .build, and ~/.local/bin symlinks that resolve into
# those trees. Unmarked siblings are kept and reported; user state is never touched.
run_uninstall() {
	trap - ERR # removals speak for themselves; the installer-shaped build_fail text would lie
	if [[ ! -d "$PREFIX" || ! -f "$PREFIX/INSTALL-INFO" ]]; then
		die "no marked nhsd install at $PREFIX (no INSTALL-INFO marker). This uninstall keys off the marker at the given --prefix and never hunts for installs elsewhere. Nothing was changed."
	fi
	local removed="" kept="" n slot tgt d un_ver
	un_ver="$(sed -n 's/^version=//p' "$PREFIX/INSTALL-INFO" | head -1)"
	# symlinks FIRST: resolving them needs the target trees still alive
	for n in nhsd nhsd-tmux; do
		slot="$HOME/.local/bin/$n"
		if [[ -L "$slot" ]]; then
			tgt="$(readlink -f -- "$slot" 2>/dev/null || true)"
			case "$tgt" in
			"$PREFIX"/*|"$OLDER"/*|"$STAGE"/*) rm -f -- "$slot"; removed+="  - $slot (symlink)\n" ;;
			*) kept+="  - $slot (symlink points outside this install — left untouched)\n" ;;
			esac
		elif [[ -e "$slot" ]]; then
			kept+="  - $slot (not a symlink — left untouched)\n"
		fi
	done
	for d in "$OLDER" "$STAGE"; do
		if [[ -e "$d" ]]; then
			if [[ -f "$d/INSTALL-INFO" ]]; then rm -rf -- "$d"; removed+="  - $d\n";
			else kept+="  - $d (no INSTALL-INFO marker — not ours to remove)\n"; fi
		fi
	done
	rm -rf -- "$PREFIX"
	removed+="  - $PREFIX (nhsd ${un_ver:-version unknown})\n"
	printf 'NHSD uninstalled\n'
	printf 'Removed:\n%b' "$removed"
	if [[ -n "$kept" ]]; then printf 'Left in place (not ours, or unmarked):\n%b' "$kept"; fi
	printf 'Deliberately never touched (yours to manage):\n  - ~/.config/nhsd, ~/.local/state/nhsd, ~/.cache/nhsd — config, session and cache\n  - the source tree and its .venv; anything the system package manager owns (/usr/bin/nhsd, /opt/nhsd)\n'
}

cleanup() {
	[[ -n "$PROBE_DIR" && -d "$PROBE_DIR" ]] && rm -rf -- "$PROBE_DIR"
	true
}
trap cleanup EXIT
trap 'build_fail "unexpected installer failure near line $LINENO"' ERR

usage() {
	cat <<'USAGE'
Usage: install.sh [--prefix DIR] [--source DIR] [--defaults]

Installs NHS Desktop (nhsd) offline into a private interpreter prefix — the same venv-layout,
vendored-wheel shape the Debian package installs at /opt/nhsd, but per-user and unprivileged.
Never uses the network, never invokes a package manager, never elevates, never edits shell rc
files, never writes outside the install prefix and the two ~/.local/bin symlinks it owns.

  --defaults      skip the optional configuration wizard and install with the shipped defaults —
                  the scripted answer. Otherwise an interactive run (terminal on both stdin and
                  stdout) offers tools/wizard.py: a stdlib curses wizard whose one output is a
                  pending preset batch in nhsd's own state directory, applied once by the desktop
                  at next boot. Cancelling the wizard ABORTS the installation — nothing is
                  installed, one log line, exit 0, because your decision is not a failure. A
                  terminal too small for the wizard's dialog says so in plain text and asks:
                  install anyway (continue without presets) or cancel. A wizard that CRASHES
                  prints one line and the install continues — it can never be why an install
                  failed. With --defaults, or with no terminal, nothing is asked and nothing is
                  written there.

  --prefix DIR   install prefix (default: ~/.local/share/nhsd). Refused if a system package
                 owns the path, if it lies inside the source tree, or if an existing DIR was
                 not created by this installer (no INSTALL-INFO marker).
  --source DIR   source tree to install from (default: the directory holding this script).
                 Must contain nhsd/ and the vendored wheels under debian/vendor/.

  --with-syntax DIR   also unpack a directory of tree-sitter wheels (the optional
                      textual[syntax]==8.2.8 extra, 16 binary wheels) into the prefix — offline.
                      The wheels are interpreter- and arch-specific (here cp313-*/aarch64) and
                      validated BEFORE any write: a bad set refuses the whole run. Compound PyPI
                      tags (dot-joined manylinux lists) are understood; core-closure wheels found
                      in the directory are skipped at any version — the prefix keeps its pins.
                      Produce one on any networked box of the same kind: pip download
                      "textual[syntax]==8.2.8" -d WHEELDIR   (the installer never fetches).
  --uninstall         remove the install at --prefix (default prefix if omitted): ONLY the
                      marker-verified prefix, its .old rollback slot, a marked stale .build, and
                      ~/.local/bin symlinks that still point into them. Never touches ~/.config,
                      ~/.local/state, ~/.cache, the source tree, .venv or system packages.
                      An unmarked target is refused — this never hunts for installs elsewhere.

Diagnostic/test seams (environment variables):
  NHSD_INSTALLER_MIN_FREE_KB          free-space floor for the disk preflight
  NHSD_INSTALLER_SIMULATE_FAILURE=S   fail after build stage S (venv|unpack|syntax|copy|
                                      compile|launchers|verify); staging removed, live kept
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
		# C5 (delivered 2026-12-04): value captured; validation runs in preflight, unpack in build.
		[[ $# -ge 2 ]] || die "the --with-syntax flag needs a wheel directory. Nothing was changed."
		SYNTAX_DIR="$2"
		shift 2
		;;
	--uninstall)
		# C6 (delivered 2026-12-04): marker-keyed removal, dispatched after path resolution.
		MODE="uninstall"
		shift
		;;
	--defaults)
		# P2 (delivered 2026-12-10): skip the pre-install configuration wizard. With it, install.sh
		# behaves exactly as it did before the wizard existed — this is the scripted/CI answer.
		DEFAULTS="yes"
		shift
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

[[ "$PREFIX" == /* ]] || PREFIX="$PWD/$PREFIX"
PREFIX="$(realpath -m -- "$PREFIX")"
STAGE="$PREFIX.build"
OLDER="$PREFIX.old"

if [[ "$MODE" == "uninstall" ]]; then
	# Uninstall needs no source tree and none of the install preflight (2)-(8): it is marker-keyed
	# removal only — deliberately ahead of SOURCE resolution, so it works after the checkout is gone.
	run_uninstall
	exit 0
fi

[[ -n "$SOURCE" ]] || SOURCE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SOURCE="$(realpath -- "$SOURCE")"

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

# (8) architecture, hoisted above (5b) because the syntax tag check needs it: recorded, never a
#     refusal for the pure-Python core (debian/control is Architecture: all and every MANIFEST
#     wheel is py3-none-any); load-bearing exactly here.
ARCH="$(uname -m)"

# (5b) --with-syntax: validate the supplied wheel dir against the exact textual[syntax] set for
#      THIS interpreter and board, before any write (an extras mistake must never half-install).
if [[ -n "$SYNTAX_DIR" ]]; then
	if [[ "$SYNTAX_DIR" != /* ]]; then SYNTAX_DIR="$PWD/$SYNTAX_DIR"; fi
	SYNTAX_DIR="$(realpath -m -- "$SYNTAX_DIR")"
	if [[ ! -d "$SYNTAX_DIR" ]]; then
		die "the --with-syntax directory $SYNTAX_DIR does not exist. Produce one offline-capable box first: pip download \"textual[syntax]==$EXPECT_TEXTUAL\" -d WHEELDIR (the wheels are binary — they must match cp3${PY_BAND_HI}-*/$ARCH here). Nothing was changed."
	fi
	declare -A seen_wheels=()
	syntax_problems=""
	shopt -s nullglob
	all_wheels=("$SYNTAX_DIR"/*.whl)
	shopt -u nullglob
	if (( ${#all_wheels[@]} == 0 )); then
		die "the --with-syntax directory $SYNTAX_DIR contains no .whl files. Nothing was changed."
	fi
	# Owner real-run defects (2026-12-04, solaris): (1) PyPI emits DOT-JOINED compound tag fields
	# (manylinux2014_aarch64.manylinux_2_17_aarch64.manylinux_2_28_aarch64) — a field is usable
	# when ANY dot-separated component is; rejection only when none is. (2) the documented D3
	# recipe downloads unpinned transitives, so NEWER core versions arrive under other filenames —
	# core is recognised by PACKAGE NAME (any version) and skipped: the staged prefix keeps the
	# vendored pins; a downloaded newer core is never unpacked. Board/interpreter rules unchanged.
	declare -a core_names=()
	for w in "${MANIFEST[@]}"; do core_names+=("${w%%-*}"); done
	for f in "${all_wheels[@]}"; do
		b="${f##*/}"
		stem="${b%.whl}"
		IFS='-' read -ra parts <<< "$stem"
		if (( ${#parts[@]} != 5 )); then syntax_problems+=" $b(not-a-5-field-wheel-tag)"; continue; fi
		name="${parts[0]}"; pytag="${parts[2]}"; abitag="${parts[3]}"; plattag="${parts[4]}"
		is_core="no"
		for cn in "${core_names[@]}"; do
			if [[ "$name" == "$cn" ]]; then is_core="yes"; break; fi
		done
		if [[ "$is_core" == "yes" ]]; then CORE_SKIPPED=$((CORE_SKIPPED + 1)); continue; fi
		is_syntax="no"
		for s in "${SYNTAX_NAMES[@]}"; do
			if [[ "$name" == "$s" ]]; then is_syntax="yes"; break; fi
		done
		if [[ "$is_syntax" != "yes" ]]; then syntax_problems+=" $b(unknown-wheel)"; continue; fi
		if [[ -n "${seen_wheels[$name]:-}" ]]; then syntax_problems+=" $b(duplicate-of-${seen_wheels[$name]})"; continue; fi
		seen_wheels[$name]="$b"
		IFS='.' read -ra py_comps <<< "$pytag"
		ok="no"
		for c in "${py_comps[@]}"; do
			case "$c" in
			py3) ok="yes" ;;
			cp3*)
				if [[ "$c" =~ ^cp3[0-9]+$ ]] && (( 10#${c:3} <= PY_BAND_HI )); then ok="yes"; fi
				;;
			esac
			if [[ "$ok" == yes ]]; then break; fi
		done
		if [[ "$ok" != yes ]]; then syntax_problems+=" $b(interpreter-tag-$pytag-unusable-on-cp3$PY_BAND_HI)"; continue; fi
		IFS='.' read -ra abi_comps <<< "$abitag"
		ok="no"
		for c in "${abi_comps[@]}"; do
			case "$c" in
			none | abi3) ok="yes" ;;
			cp3*)
				if [[ "$c" =~ ^cp3[0-9]+$ ]] && (( 10#${c:3} <= PY_BAND_HI )); then ok="yes"; fi
				;;
			esac
			if [[ "$ok" == yes ]]; then break; fi
		done
		if [[ "$ok" != yes ]]; then syntax_problems+=" $b(abi-tag-$abitag)"; continue; fi
		IFS='.' read -ra plat_comps <<< "$plattag"
		ok="no"
		for c in "${plat_comps[@]}"; do
			case "$c" in
			any | "linux_$ARCH" | manylinux_*_"$ARCH" | manylinux[0-9]*_"$ARCH" | musllinux_*_"$ARCH")
				ok="yes"
				;;
			esac
			if [[ "$ok" == yes ]]; then break; fi
		done
		if [[ "$ok" != yes ]]; then syntax_problems+=" $b(platform-$plattag-vs-board-$ARCH)"; continue; fi
	done
	missing_syntax=""
	for s in "${SYNTAX_NAMES[@]}"; do
		if [[ -z "${seen_wheels[$s]:-}" ]]; then missing_syntax+=" $s"; fi
	done
	if [[ -n "$missing_syntax" || -n "$syntax_problems" ]]; then
		die "--with-syntax wheel set rejected:${missing_syntax:+ missing:$missing_syntax;}${syntax_problems:+ unusable:${syntax_problems%;}} It must be exactly the textual[syntax]==$EXPECT_TEXTUAL tree-sitter set built for this interpreter (cp3${PY_BAND_HI}) and board ($ARCH). Nothing was changed."
	fi
	for s in "${SYNTAX_NAMES[@]}"; do SYNTAX_OK_FILES+=("${seen_wheels[$s]}"); done
	SYNTAX_MODULES=("${SYNTAX_NAMES[@]}") # module name == wheel stem (verified against .venv 2026-12-04)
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

log "preflight passed — python3 $("$PYTHON3" -V 2>&1), arch $ARCH, source $SOURCE"
log "target $PREFIX (staging $STAGE)"

# ------------------------------------------------------- pre-install configuration wizard (P2) --
# The seam is deliberate: every D6 refusal has passed, so the wizard is never asked on a run that was
# going to die anyway, and no write of the staging build has begun, so declining or crashing changes
# nothing about the install. THIS SCRIPT STILL NEVER TOUCHES THE STATE ROOT: it runs one stdlib python3
# program and inherits its terminal. installer-plan.md D7, amended narrowly for this step by owner
# ruling W-R3 (architecture/README.md, later-rulings table) — tools/wizard.py may write the one pending
# preset batch; the installer proper writes nothing there, and a test pins that this block names no
# state path at all.
# Gates (owner ruling W-R8, all three required): --defaults not given, both stdin and stdout are
# terminals, and the wizard file is in the source tree. Any one failing prints one plain line and the
# install continues byte-for-byte as it did before the wizard existed.
# Exit-code contract (owner ruling W2/R1, 2026-12-27, pinned on BOTH sides): the wizard exits 0 to
# proceed — written, skipped, install-anyway, or any wizard-internal non-fatal outcome — and exits 10
# when the user CANCELLED, which aborts the whole install here, before the staging build's first write,
# with exit 0 (a user decision is not a failure). Any OTHER nonzero is a crash: it stays out of the ERR
# trap (the command is the left side of an `||` list, so errexit never sees it) and the install
# continues with one log line, exactly as before W2.
WIZARD_SCRIPT="$SOURCE/tools/wizard.py"
if [[ "$DEFAULTS" == "yes" ]]; then
	log "wizard skipped (--defaults): installing with the shipped defaults, nothing asked"
elif [[ ! -t 0 || ! -t 1 ]]; then
	log "wizard skipped (non-interactive)"
elif [[ ! -f "$WIZARD_SCRIPT" ]]; then
	log "wizard skipped (no tools/wizard.py in the source tree)"
else
	log "configuration wizard — arrows/Tab move focus, Enter activates, Esc cancels (cancelling aborts the install)"
	wizard_code=0
	"$PYTHON3" "$WIZARD_SCRIPT" --themes-dir "$SOURCE/nhsd/themes" || wizard_code=$?
	if [[ "$wizard_code" == "10" ]]; then
		log "installation cancelled — nothing was installed"
		exit 0
	fi
	if [[ "$wizard_code" != "0" ]]; then
		log "wizard exited unexpectedly — continuing the install without presets"
	fi
fi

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

if (( ${#SYNTAX_OK_FILES[@]} > 0 )); then
	log "unpacking the syntax extra (${#SYNTAX_OK_FILES[@]} tree-sitter wheels${CORE_SKIPPED:+, $CORE_SKIPPED core duplicates skipped})"
	for b in "${SYNTAX_OK_FILES[@]}"; do
		"$PYTHON3" -m zipfile -e "$SYNTAX_DIR/$b" "$SITE/" \
			|| build_fail "failed to unpack syntax wheel $b into the staged prefix."
	done
fi
maybe_fail syntax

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
syntax_wheels=${#SYNTAX_OK_FILES[@]}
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
if (( ${#SYNTAX_OK_FILES[@]} > 0 )); then
	syntax_probe="$( { cd / && "$STAGE/bin/python3" -P -E -c 'import importlib, sys
for m in sys.argv[1:]:
    importlib.import_module(m)
print("modules imported:", len(sys.argv) - 1)' "${SYNTAX_MODULES[@]}"; } 2>&1 )" \
		|| build_fail "syntax verify: the tree-sitter modules failed to import through the staged interpreter:
$syntax_probe"
	log "syntax verify passed: ${#SYNTAX_MODULES[@]} tree-sitter modules import (highlighting will load)"
else
	if { cd / && "$STAGE/bin/python3" -P -E -c 'import tree_sitter' >/dev/null 2>&1; }; then
		build_fail "staged prefix unexpectedly provides tree_sitter without --with-syntax — the core closure must stay pure-Python."
	fi
	log "syntax degradation verified: no tree_sitter in the prefix — the IDE opens plain text, exactly as designed"
fi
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
	# Owner defect (2026-12-04 real run): the installer's OWN ~/.local/bin symlink was reported
	# as foreign because the literal path never starts with $PREFIX. Resolve with realpath before
	# comparing — the symlink IS the install; a genuinely foreign nhsd still resolves outside
	# $PREFIX and keeps the NOT-this-install branch. Both directions are regression-tested.
	first_real="$(realpath -m -- "$first_res" 2>/dev/null || printf '%s' "$first_res")"
	path_line="login shell resolves nhsd to: $first_res"
	case "$first_real" in
	"$PREFIX"/bin/*) path_line+="   — exactly this install (reached through its own ~/.local/bin symlink)." ;;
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
if (( ${#SYNTAX_OK_FILES[@]} > 0 )); then
	syntax_state="INSTALLED — ${#SYNTAX_OK_FILES[@]} tree-sitter wheels unpacked from $SYNTAX_DIR; grammar imports verified through the staged interpreter before the swap. The IDE highlights."
else
	syntax_state="not installed — the IDE opens plain text, exactly as designed (verified during staging: no tree_sitter in the prefix). To add offline: install.sh --with-syntax WHEELDIR — a directory of the 16 binary tree-sitter wheels matching this interpreter (cp3${PY_BAND_HI}) and board ($ARCH); the production recipe is architecture/installer-plan.md D3."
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
   Uninstall:  install.sh --uninstall --prefix $PREFIX
               Removes only this prefix, its rollback slot and its own $BINHOME symlinks.
               Nothing you configured is ever removed by install, upgrade or uninstall:
               ~/.config/nhsd, ~/.local/state/nhsd and ~/.cache/nhsd belong to you.
============================================================
REPORT
log "done."
