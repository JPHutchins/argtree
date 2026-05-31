from typing import Literal

import pytest
from typing_extensions import assert_type

from argtree import build_parser
from examples.mypy_cli import Mypy, parse_mypy
from examples.mypy_original import build_parser as build_argparse

PARITY_CASES = [
	[],
	["--strict", "-n", "4", "src", "tests"],
	["--follow-imports", "silent", "--exclude", "a", "--exclude", "b", "pkg"],
	["-vvv", "--python-version", "3.13", "--platform", "linux"],
	["--no-incremental", "--ignore-missing-imports", "--cache-dir", "d"],
]


@pytest.mark.parametrize("argv", PARITY_CASES)
def test_argtree_parses_identically_to_argparse(argv: list[str]) -> None:
	expected = vars(build_argparse().parse_args(argv))
	assert parse_mypy(argv)._asdict() == expected


def test_static_field_types() -> None:
	parsed = parse_mypy([])
	assert_type(parsed, Mypy)
	assert_type(parsed.verbose, int)
	assert_type(parsed.python_version, str | None)
	assert_type(parsed.follow_imports, Literal["normal", "silent", "skip", "error"])
	assert_type(parsed.exclude, list[str])
	assert_type(parsed.files, list[str])


def test_invalid_follow_imports_choice_is_rejected() -> None:
	with pytest.raises(SystemExit):
		parse_mypy(["--follow-imports", "bogus"])


def test_non_integer_num_workers_is_rejected() -> None:
	with pytest.raises(SystemExit):
		parse_mypy(["-n", "not-an-int"])


def test_argument_groups_appear_in_help() -> None:
	help_text = build_parser(Mypy).format_help()
	assert "Platform configuration" in help_text
	assert "Import discovery" in help_text
