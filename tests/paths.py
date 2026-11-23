"""Absolute repo paths for tests.

AppTest.from_file resolves relative paths against the calling test file, not the
cwd, so tests build script paths from the repo root instead.
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
