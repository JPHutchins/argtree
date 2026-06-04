"""Static-typing tests — the reason argtree exists.

Every ``assert_type`` below is verified by ``mypy --strict`` and ``pyright``
(strict) in CI; ``assert_type`` fails the type-check gate both when a result
type is wrong and when it has silently widened to ``Any``. The functions also
run under pytest so the runtime values are confirmed to match the static types.

The commands are ``NamedTuple``s (argtree's recommended style) written
root-first: the root forward-references the subcommands defined below it, which
both reads top-down and exercises ``get_type_hints`` forward-reference
resolution. ``test_subcommands`` covers the frozen-dataclass form.
"""

from __future__ import annotations

import argparse
import enum
from pathlib import Path
from typing import Literal, NamedTuple

from typing_extensions import assert_type

from argtree import arg, build_parser, command, from_namespace, parse


class Sign(enum.Enum):
	yes = "yes"
	no = "no"


class Git(NamedTuple):
	command: Add | Commit | Remote
	git_dir: Path | None = arg("--git-dir")
	verbose: int = arg("-v", action="count", default=0)


class Add(NamedTuple):
	paths: list[str] = arg(positional=True)
	all: bool = arg("-A", "--all")


class Commit(NamedTuple):
	message: str = arg("-m", "--message")
	amend: bool = False
	sign: Sign = Sign.no
	pretty: Literal["short", "full"] = "short"


class Remote(NamedTuple):
	command: RemoteAdd | RemoteRemove
	verbose: bool = arg("-v", "--verbose")


@command(name="add")
class RemoteAdd(NamedTuple):
	name: str = arg(positional=True)
	url: str = arg(positional=True)


@command(name="remove", aliases=["rm"])
class RemoteRemove(NamedTuple):
	name: str = arg(positional=True)


def test_parse_returns_the_exact_spec_type() -> None:
	git = parse(Git, ["add", "src"])
	assert_type(git, Git)
	assert isinstance(git, Git)


def test_build_parser_returns_an_argument_parser() -> None:
	assert_type(build_parser(Git), argparse.ArgumentParser)


class LoudParser(argparse.ArgumentParser):
	pass


def test_build_parser_with_parser_class_returns_the_subclass() -> None:
	assert_type(build_parser(Git, parser_class=LoudParser), LoudParser)
	assert_type(build_parser(Git), argparse.ArgumentParser)


def test_from_namespace_returns_the_exact_spec_type() -> None:
	namespace = build_parser(Git).parse_args(["commit", "-m", "x"])
	assert_type(from_namespace(Git, namespace), Git)


def test_scalar_and_optional_field_types() -> None:
	git = parse(Git, ["add", "src"])
	assert_type(git.verbose, int)
	assert_type(git.git_dir, Path | None)


def test_match_narrows_subcommand_and_field_types() -> None:
	git = parse(Git, ["add", "src", "tests"])
	match git.command:
		case Add() as add:
			assert_type(add, Add)
			assert_type(add.paths, list[str])
			assert_type(add.all, bool)
			assert add.paths == ["src", "tests"]
		case Commit() as commit:
			assert_type(commit.message, str)
			assert_type(commit.sign, Sign)
			assert_type(commit.pretty, Literal["short", "full"])
			raise AssertionError
		case Remote():
			raise AssertionError


def test_nested_match_narrows_two_levels() -> None:
	git = parse(Git, ["remote", "rm", "origin"])
	match git.command:
		case Remote() as remote:
			assert_type(remote, Remote)
			assert_type(remote.verbose, bool)
			match remote.command:
				case RemoteAdd() as remote_add:
					assert_type(remote_add.url, str)
					raise AssertionError
				case RemoteRemove() as remote_remove:
					assert_type(remote_remove.name, str)
					assert remote_remove.name == "origin"
		case Add() | Commit():
			raise AssertionError


# A four-level tree, with @command decorators on the happy-path nodes at every
# depth, proves the recursive reconstruction never erases a type — a single
# erased level (e.g. a non-generic decorator) would collapse the chain to `type`
# and fail the assert_type / match-narrowing checks below at that depth.


class App(NamedTuple):
	command: Database | Cache


@command(name="db")
class Database(NamedTuple):
	command: DbBackup | DbRestore


class Cache(NamedTuple):
	flush: bool = arg("--flush")


@command(name="backup")
class DbBackup(NamedTuple):
	command: BackupCreate | BackupList


class DbRestore(NamedTuple):
	snapshot: str = arg(positional=True)


@command(name="create")
class BackupCreate(NamedTuple):
	name: str = arg(positional=True)
	full: bool = arg("--full")


class BackupList(NamedTuple):
	pass


def test_deep_recursion_preserves_types_at_every_level() -> None:
	app = parse(App, ["db", "backup", "create", "main", "--full"])
	assert_type(app, App)
	assert_type(app.command, Database | Cache)
	match app.command:
		case Database() as database:
			assert_type(database, Database)
			match database.command:
				case DbBackup() as db_backup:
					assert_type(db_backup, DbBackup)
					match db_backup.command:
						case BackupCreate() as backup_create:
							assert_type(backup_create, BackupCreate)
							assert_type(backup_create.name, str)
							assert_type(backup_create.full, bool)
							assert (backup_create.name, backup_create.full) == ("main", True)
						case BackupList():
							raise AssertionError
				case DbRestore():
					raise AssertionError
		case Cache():
			raise AssertionError
