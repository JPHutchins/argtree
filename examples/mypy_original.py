"""mypy's CLI as plain argparse — the "before" for the side-by-side with mypy_cli.

Adapted from https://github.com/python/mypy/blob/v1.20.2/mypy/main.py
(``process_options``), MIT licensed (Copyright (c) 2012 Jukka Lehtosalo).

Trimmed to the slice mirrored by :mod:`examples.mypy_cli`. mypy internals
(the ``parse_version`` ``type=``, ``CapturableArgumentParser``, and
non-identifier dests such as ``"special-opts:files"``) are replaced with
plain-argparse equivalents, and each ``dest`` is set to the matching argtree
field name, so the two parsers can be compared argument-for-argument in the
tests. The ``add_argument`` calls otherwise read as they do upstream.
"""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
	"""Build the (sliced) mypy parser; dests match :class:`examples.mypy_cli.Mypy`."""
	parser = argparse.ArgumentParser(prog="mypy", description="Optional static typing for Python.")
	parser.add_argument("-v", "--verbose", action="count", default=0, dest="verbose")

	platform_group = parser.add_argument_group("Platform configuration")
	platform_group.add_argument("--python-version", metavar="x.y", dest="python_version")
	platform_group.add_argument("--platform", metavar="PLATFORM", dest="platform")

	imports_group = parser.add_argument_group("Import discovery")
	imports_group.add_argument(
		"--ignore-missing-imports", action="store_true", dest="ignore_missing_imports"
	)
	imports_group.add_argument(
		"--follow-imports",
		choices=["normal", "silent", "skip", "error"],
		default="normal",
		dest="follow_imports",
	)

	parser.add_argument("--strict", action="store_true", dest="strict")
	parser.add_argument("-n", "--num-workers", type=int, default=0, dest="num_workers")
	parser.add_argument("--no-incremental", action="store_false", dest="incremental")
	parser.add_argument("--cache-dir", metavar="DIR", dest="cache_dir")
	parser.add_argument("--exclude", action="append", metavar="PATTERN", default=[], dest="exclude")
	parser.add_argument("files", nargs="*", metavar="files")
	return parser
