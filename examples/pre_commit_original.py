"""pre-commit's CLI as plain argparse — the "before" for the side-by-side.

Adapted from https://github.com/pre-commit/pre-commit/blob/v4.6.0/pre_commit/main.py
MIT licensed (Copyright (c) 2014 Anthony Sottile). Trimmed to the subcommands
mirrored by :mod:`examples.pre_commit_cli`, with the same shared-option helpers
(``add_color``, ``add_hook_type``) that the original factors out, and dests set
to the matching argtree field names. ``clientlib.transform_stage`` (an
alias-normalizing ``type=``) is omitted as a pre-commit internal.
"""

from __future__ import annotations

import argparse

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


def _add_color(parser: argparse.ArgumentParser) -> None:
	parser.add_argument(
		"--color", choices=["auto", "always", "never"], default="auto", dest="color"
	)


def _add_hook_type(parser: argparse.ArgumentParser) -> None:
	parser.add_argument("-t", "--hook-type", choices=HOOK_TYPES, action="append", dest="hook_types")


def build_parser() -> argparse.ArgumentParser:
	"""Build the (sliced) pre-commit parser mirrored by :mod:`examples.pre_commit_cli`."""
	parser = argparse.ArgumentParser(prog="pre-commit")
	subparsers = parser.add_subparsers(dest="command", required=True)

	autoupdate = subparsers.add_parser("autoupdate")
	_add_color(autoupdate)
	autoupdate.add_argument("-c", "--config", default=".pre-commit-config.yaml", dest="config")
	autoupdate.add_argument("--bleeding-edge", action="store_true", dest="bleeding_edge")
	autoupdate.add_argument("--freeze", action="store_true", dest="freeze")
	autoupdate.add_argument("--repo", action="append", metavar="REPO", default=[], dest="repos")
	autoupdate.add_argument("-j", "--jobs", type=int, default=1, dest="jobs")

	clean = subparsers.add_parser("clean")
	_add_color(clean)

	install = subparsers.add_parser("install")
	_add_color(install)
	install.add_argument("-c", "--config", default=".pre-commit-config.yaml", dest="config")
	install.add_argument("-f", "--overwrite", action="store_true", dest="overwrite")
	install.add_argument("--install-hooks", action="store_true", dest="install_hooks")
	_add_hook_type(install)
	install.add_argument("--allow-missing-config", action="store_true", dest="allow_missing_config")

	init_templatedir = subparsers.add_parser("init-templatedir")
	init_templatedir.add_argument("directory")
	_add_color(init_templatedir)
	init_templatedir.add_argument(
		"--no-allow-missing-config", action="store_false", dest="allow_missing_config"
	)
	_add_hook_type(init_templatedir)

	run = subparsers.add_parser("run")
	_add_color(run)
	run.add_argument("hook", nargs="?")
	run.add_argument("--verbose", "-v", action="store_true", dest="verbose")
	mutex = run.add_mutually_exclusive_group()
	mutex.add_argument("--all-files", "-a", action="store_true", dest="all_files")
	mutex.add_argument("--files", nargs="*", default=[], dest="files")
	run.add_argument("--hook-stage", choices=STAGES, default="pre-commit", dest="hook_stage")
	return parser
