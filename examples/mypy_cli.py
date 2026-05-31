"""mypy's CLI (a representative slice), translated to argtree.

A worked example adapted from a real, widely-used argparse CLI: mypy builds one
flat ``ArgumentParser`` with many ``add_argument_group`` sections. This slice
exercises argument groups, ``count``, ``choices``, ``store_false``, ``append``,
``type=int``, and a ``nargs="*"`` positional.

Attribution
-----------
Source: https://github.com/python/mypy ``mypy/main.py`` (``process_options``) @ v1.20.2
License: MIT (Copyright (c) 2012 Jukka Lehtosalo and contributors)

The original plain-argparse version is in :mod:`examples.mypy_original`; the
README shows the two side by side and the tests assert this translation parses
identically to it. mypy's ``parse_version`` ``type=`` and its non-identifier
dests (``"special-opts:files"``) are mypy internals; argtree derives each
field's namespace key from the field name, so the field name is the attribute
and no ``dest`` is needed.

    >>> parse_mypy(["--strict", "-n", "4", "src", "tests"])
    Mypy(verbose=0, python_version=None, platform=None, ignore_missing_imports=False, follow_imports='normal', strict=True, num_workers=4, incremental=True, cache_dir=None, exclude=[], files=['src', 'tests'])
    >>> m = parse_mypy(["--follow-imports", "silent", "--exclude", "a", "--exclude", "b", "pkg"])
    >>> (m.follow_imports, m.exclude, m.files)
    ('silent', ['a', 'b'], ['pkg'])
    >>> parse_mypy(["--no-incremental", "x"]).incremental
    False
"""

from __future__ import annotations

from typing import Literal, NamedTuple

from argtree import arg, parse


def parse_mypy(argv: list[str]) -> Mypy:
	"""Parse ``argv`` as a (sliced) mypy command line.

	>>> parse_mypy(["-vv"]).verbose
	2
	>>> parse_mypy(["--python-version", "3.13"]).python_version
	'3.13'
	"""
	return parse(Mypy, argv)


class Mypy(NamedTuple):
	"""Optional static typing for Python."""

	verbose: int = arg("-v", "--verbose", action="count", default=0)
	python_version: str | None = arg(
		"--python-version", metavar="x.y", group="Platform configuration"
	)
	platform: str | None = arg("--platform", metavar="PLATFORM", group="Platform configuration")
	ignore_missing_imports: bool = arg("--ignore-missing-imports", group="Import discovery")
	follow_imports: Literal["normal", "silent", "skip", "error"] = arg(
		"--follow-imports", default="normal", group="Import discovery"
	)
	strict: bool = arg("--strict")
	num_workers: int = arg("-n", "--num-workers", default=0)
	incremental: bool = arg("--no-incremental", action="store_false")
	cache_dir: str | None = arg("--cache-dir", metavar="DIR")
	exclude: list[str] = arg("--exclude", action="append", metavar="PATTERN")
	files: list[str] = arg(positional=True)
