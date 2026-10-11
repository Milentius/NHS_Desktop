# nhsd development commands (architecture.md §0: explicit .venv/bin/python, works with or without
# activating the virtualenv). Nothing here installs into the system Python.

PY = .venv/bin/python

.PHONY: help run run-tmux test smoke bench-term venv

help:
	@echo "run        start the desktop in the project venv"
	@echo "run-tmux   start it under the tmux survival wrapper (P8, §7)"
	@echo "test       run the P0 test suite"
	@echo "smoke      CLI checks that must not start the UI"
	@echo "bench-term P10 terminal-parser throughput report + gate (§8 measured discipline)"
	@echo "venv       create .venv and install the two declared dependencies"

run:
	$(PY) -m nhsd

run-tmux:
	$(PY) -m nhsd.tmux_wrapper

test:
	$(PY) -m unittest discover -s tests -t .

smoke:
	$(PY) -m nhsd --version
	$(PY) -m nhsd --help

# §11 P10 gate 4: the throughput number printed here is the one the delivered note records;
# the gate itself runs inside `make test` (tests/test_term_bench.py).
bench-term:
	$(PY) -m tests.test_term_bench

venv:
	python3 -m venv .venv
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install textual rich
