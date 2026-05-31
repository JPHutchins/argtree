import pytest
from typing_extensions import assert_type

from examples.pre_commit_cli import (
	Autoupdate,
	Clean,
	InitTemplateDir,
	Install,
	PreCommit,
	Run,
	parse_pre_commit,
)
from examples.pre_commit_original import build_parser as build_argparse

# Cases where every append-without-default option (only --hook-type here) is
# either given or absent for the chosen subcommand, so the argtree result and
# the argparse namespace agree field-for-field with no normalization.
PARITY_CASES = [
	["clean"],
	["autoupdate", "--repo", "x", "--repo", "y", "-j", "4"],
	["run", "--files", "a.py", "b.py"],
	["run", "-a", "-v"],
	["install", "-t", "pre-push", "-t", "commit-msg", "-f"],
	["init-templatedir", "tmpl", "-t", "pre-commit", "--no-allow-missing-config"],
]


@pytest.mark.parametrize("argv", PARITY_CASES)
def test_chosen_subcommand_parses_identically_to_argparse(argv: list[str]) -> None:
	namespace = vars(build_argparse().parse_args(argv))
	command = parse_pre_commit(argv).command
	expected = {key: value for key, value in namespace.items() if key != "command"}
	assert command._asdict() == expected


def test_static_subcommand_narrowing() -> None:
	parsed = parse_pre_commit(["run", "-a"])
	assert_type(parsed, PreCommit)
	match parsed.command:
		case Run() as run:
			assert_type(run.all_files, bool)
			assert_type(run.files, list[str])
			assert_type(run.hook, str | None)
			assert run.all_files is True
		case Autoupdate() | Clean() | Install() | InitTemplateDir():
			raise AssertionError


def test_files_mutex_with_all_files_is_rejected() -> None:
	with pytest.raises(SystemExit):
		parse_pre_commit(["run", "--all-files", "--files", "a.py"])


def test_invalid_hook_stage_choice_is_rejected() -> None:
	with pytest.raises(SystemExit):
		parse_pre_commit(["run", "--hook-stage", "bogus"])


def test_invalid_hook_type_choice_is_rejected() -> None:
	with pytest.raises(SystemExit):
		parse_pre_commit(["install", "-t", "not-a-hook"])


def test_missing_subcommand_is_required() -> None:
	with pytest.raises(SystemExit):
		parse_pre_commit([])


def test_run_collects_files_and_optional_positional_hook() -> None:
	command = parse_pre_commit(["run", "black", "--files", "a.py", "b.py"]).command
	assert isinstance(command, Run)
	assert (command.hook, command.files, command.all_files) == ("black", ["a.py", "b.py"], False)


def test_store_false_defaults_true_without_the_flag() -> None:
	command = parse_pre_commit(["init-templatedir", "tmpl"]).command
	assert isinstance(command, InitTemplateDir)
	assert (command.directory, command.allow_missing_config) == ("tmpl", True)
