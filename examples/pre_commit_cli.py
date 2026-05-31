"""pre-commit's CLI, translated to argtree.

A worked example adapted from a real, widely-used argparse CLI: the ``pre-commit``
framework's command tree (nested subcommands, a mutually-exclusive group,
``append`` options, ``choices``, ``store_false``, and an optional positional).

Because of ``from __future__ import annotations`` the tree is written root-first:
the :class:`PreCommit` root forward-references the subcommand classes defined
below it, and argtree resolves them via ``typing.get_type_hints`` at parse time.

Attribution
-----------
Source: https://github.com/pre-commit/pre-commit ``pre_commit/main.py`` @ v4.6.0
License: MIT (Copyright (c) 2014 Anthony Sottile)

The original plain-argparse version is in :mod:`examples.pre_commit_original`
(same subcommands and options, including pre-commit's shared-option helpers);
the README shows the two side by side, and the tests check this translation's
behavior. Each subcommand is a frozen dataclass and the subcommand slot is the
``Union`` of them. ``clientlib.transform_stage`` (an alias-normalizing ``type``)
is omitted as a pre-commit internal; everything else maps directly.

    >>> parse_pre_commit(["run", "--all-files", "-v"]).command
    Run(color='auto', hook=None, verbose=True, all_files=True, files=[], hook_stage='pre-commit')
    >>> parse_pre_commit(["autoupdate", "--repo", "x", "--repo", "y", "-j", "4"]).command
    Autoupdate(color='auto', config='.pre-commit-config.yaml', bleeding_edge=False, freeze=False, repos=['x', 'y'], jobs=4)
"""

from __future__ import annotations

from typing import Literal, NamedTuple

from argtree import arg, command, parse

Color = Literal["auto", "always", "never"]
"""``--color`` choices; pre-commit adds this option to every subcommand."""

HOOK_TYPES = (
	"commit-msg",
	"post-checkout",
	"post-commit",
	"post-merge",
	"post-rewrite",
	"pre-commit",
	"pre-merge-commit",
	"pre-push",
	"pre-rebase",
	"prepare-commit-msg",
)
STAGES = (*HOOK_TYPES, "manual")


class PreCommit(NamedTuple):
	"""A framework for managing and maintaining multi-language git hooks."""

	command: Autoupdate | Clean | Install | InitTemplateDir | Run


def parse_pre_commit(argv: list[str]) -> PreCommit:
	"""Parse ``argv`` as a pre-commit command line.

	>>> parse_pre_commit(["clean"]).command
	Clean(color='auto')
	>>> parse_pre_commit(["clean", "--color", "never"]).command
	Clean(color='never')
	"""
	return parse(PreCommit, argv)


@command(name="autoupdate")
class Autoupdate(NamedTuple):
	"""Auto-update pre-commit config to the latest repos' versions."""

	color: Color = arg("--color", default="auto")
	config: str = arg("-c", "--config", default=".pre-commit-config.yaml")
	bleeding_edge: bool = arg("--bleeding-edge")
	freeze: bool = arg("--freeze")
	repos: list[str] = arg("--repo", action="append", metavar="REPO")
	jobs: int = arg("-j", "--jobs", default=1)


@command(name="clean")
class Clean(NamedTuple):
	"""Clean out pre-commit files."""

	color: Color = arg("--color", default="auto")


@command(name="install")
class Install(NamedTuple):
	"""Install the pre-commit script."""

	color: Color = arg("--color", default="auto")
	config: str = arg("-c", "--config", default=".pre-commit-config.yaml")
	overwrite: bool = arg("-f", "--overwrite")
	install_hooks: bool = arg("--install-hooks")
	hook_types: list[str] = arg("-t", "--hook-type", action="append", choices=HOOK_TYPES)
	allow_missing_config: bool = arg("--allow-missing-config")


@command(name="init-templatedir")
class InitTemplateDir(NamedTuple):
	"""Install hook script in a directory for `git config init.templateDir`."""

	directory: str = arg(positional=True)
	color: Color = arg("--color", default="auto")
	allow_missing_config: bool = arg("--no-allow-missing-config", action="store_false")
	hook_types: list[str] = arg("-t", "--hook-type", action="append", choices=HOOK_TYPES)


@command(name="run")
class Run(NamedTuple):
	"""Run hooks."""

	color: Color = arg("--color", default="auto")
	hook: str | None = arg(positional=True, nargs="?", help="A single hook-id to run")
	verbose: bool = arg("--verbose", "-v")
	all_files: bool = arg("--all-files", "-a", group="mutex", exclusive=True)
	files: list[str] = arg("--files", group="mutex", exclusive=True)
	hook_stage: str = arg("--hook-stage", choices=STAGES, default="pre-commit")
