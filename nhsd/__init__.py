"""The nhsd terminal desktop (§14 decision 1: this name is also the config/state/cache directory)."""

import logging

__version__ = "0.1.0"

# Library idiom: never let an unconfigured parent logger fall back to stderr. setup_logging() in
# nhsd.services.logging installs the real sinks; Textual owns stdout, and stray stderr writes from a
# library default are noise over SSH (§9).
logging.getLogger(__name__).addHandler(logging.NullHandler())
