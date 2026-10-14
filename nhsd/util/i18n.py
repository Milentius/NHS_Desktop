"""gettext plumbing for the UI — markers and lookup path, no translations shipped (§13, §11 P21).

The one job here is that a marked string behaves *exactly* as it did before it was marked until a
translator installs an ``nhsd`` catalogue: the default is ``gettext.NullTranslations`` semantics,
not an error state (§13: "do the extraction plumbing, not the 12 languages"). Stdlib ``gettext``
only (§10 lists it as *the* aggressive-stdlib answer); no dependency, no worker, no subprocess.

Catalogue layout and precedence (§6's XDG rules, applied to read-only data):

* user data directory — ``$XDG_DATA_HOME``, else ``~/.local/share`` — searched **first**;
* system data directories — ``$XDG_DATA_DIRS`` split on ``:``, else the XDG spec default
  ``/usr/local/share:/usr/share`` — searched in the order they are listed.

A set-but-relative or empty variable is invalid and ignored, exactly the rule §6 states for the
config variables (``util/paths.py``), and an unset ``$HOME`` falls back to the passwd entry.
Inside each directory the catalogue lives where gettext puts every domain:
``<dir>/locale/<language>/LC_MESSAGES/nhsd.mo``. The domain name already namespaces the file, so
there is no extra ``/nhsd`` layer of the app's own here — that is also where a `.deb` (§11 P22)
installs locales without a path patch.

Language selection is Python's documented ``gettext`` behaviour, unchanged: the first of
``LANGUAGE`` (a colon-separated priority list), ``LC_ALL``, ``LC_MESSAGES``, ``LANG`` that is set
decides the languages tried, and the ``C``/POSIX locale (or no catalogue anywhere) selects the
NullTranslations path — marked strings then render as their original English text. There is
deliberately **no language-picker UI and no invented precedence rule**; these env vars are the
documented interface (§13's "no 12 languages" reads the same way).

A missing, truncated, or corrupt ``.mo`` is *data*, not a crash: every catalogue candidate is
tried in order, unreadable ones are skipped, and if nothing parses the domain stays
``NullTranslations`` (§6: never brick the only UI).

The domain is resolved **lazily** — importing this module binds only names (§8: shallow import
graph at startup); the first lookup is what touches the filesystem, and the resolved object is
cached for the process lifetime. ``reset_domain`` re-checks after the environment changed, which
is what a test or a re-exec after a packaging fix uses.
"""

from __future__ import annotations

import gettext
import os
import struct

__all__ = ["DOMAIN", "locale_dirs", "ngettext", "reset_domain", "_"]

#: The translation domain (§11 P21): catalogues are ``nhsd.mo`` files, and P22 ships the ``.pot``.
DOMAIN = "nhsd"

# What a corrupt catalogue actually raises on the load path (bad magic → OSError, short or
# mangled frames → struct.error/ValueError, a vanished file → OSError). Everything from one
# unreadable `.mo` to a symlink loop degrades to the next candidate, never to a crash.
_UNREADABLE = (OSError, ValueError, struct.error)

_domain: gettext.NullTranslations | None = None


def _user_data_base() -> str:
    """The XDG *user data* root (no app subdirectory): ``$XDG_DATA_HOME`` else ``~/.local/share``."""
    from nhsd.util.paths import home_dir  # local import: the resolver reads $HOME live

    raw = os.environ.get("XDG_DATA_HOME", "")
    base = raw if raw and os.path.isabs(raw) else str(home_dir() / ".local" / "share")
    return os.path.join(base, "locale")


def locale_dirs() -> list[str]:
    """Locale roots in search order: the user data dir first, then ``$XDG_DATA_DIRS``.

    Relative or empty entries are invalid per §6's XDG rule and skipped; an unset or wholly
    invalid ``$XDG_DATA_DIRS`` falls back to the spec default. The list is computed on every call
    — it is a handful of string joins, and the environment may legitimately differ between
    ``reset_domain`` calls.
    """
    raw = os.environ.get("XDG_DATA_DIRS", "")
    candidates = [part for part in raw.split(":") if part and os.path.isabs(part)] or [
        "/usr/local/share",
        "/usr/share",
    ]
    return [_user_data_base()] + [os.path.join(part, "locale") for part in candidates]


def _requested_languages() -> list[str]:
    """The raw language list from the environment, before gettext expands aliases.

    ``gettext`` itself reads ``LANGUAGE`` → ``LC_ALL`` → ``LC_MESSAGES`` → ``LANG`` (first set
    wins; ``LANGUAGE`` is a colon-separated priority list). Repeating that lookup here is what
    lets §8's fast path decide whether *any* real translation was asked for without importing
    ``locale`` or touching the filesystem.
    """
    for envar in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(envar, "")
        if value:
            return value.split(":")
    return []


def _load_domain() -> gettext.NullTranslations:
    """First readable catalogue across the locale dirs; else the identity domain.

    Lazy and cheap on the path the desktop actually boots on: when no translation is requested
    (no ``LANGUAGE``/``LC_*``/``LANG`` set, or the request resolves to the ``C``/POSIX locale)
    gettext would load nothing — ``gettext.find`` breaks at ``"C"`` — so we return
    ``NullTranslations`` directly, without importing ``locale`` or probing the filesystem. That
    keeps the first ``_()`` (which runs at import time inside startup-path class bodies) inside
    §8's shallow-import budget, and it is the "no catalogues installed ⇒ identical behaviour"
    rule from §13/P21, not an approximation of it.

    When a real language *is* requested, the search defers to ``gettext.translation`` per locale
    root so the documented alias expansion, ``.mo`` precedence, and ``C`` fall-through stay exactly
    Python's own (§8's "consume before adding" applied to the stdlib); one call per root preserves
    user-over-system precedence, and an unreadable candidate is skipped, not fatal.
    """
    requested = _requested_languages()
    if not requested or all(lang in ("C", "POSIX") for lang in requested):
        return gettext.NullTranslations()
    for directory in locale_dirs():
        try:
            return gettext.translation(DOMAIN, localedir=directory)
        except _UNREADABLE:
            continue
    return gettext.NullTranslations()


def _domain_translations() -> gettext.NullTranslations:
    global _domain
    if _domain is None:
        _domain = _load_domain()
    return _domain


def reset_domain() -> gettext.NullTranslations:
    """Forget the cached domain so the next lookup re-resolves locale dirs and env."""
    global _domain
    _domain = None
    return _load_domain()


def _(message: str) -> str:
    """Marked singular string: the catalogue answer if one exists, the original otherwise."""
    return _domain_translations().gettext(message)


def ngettext(singular: str, plural: str, count: int) -> str:
    """Marked singular/plural pair, chosen by ``count`` (the count itself stays outside, as data)."""
    return _domain_translations().ngettext(singular, plural, count)
