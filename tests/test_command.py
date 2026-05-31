from dataclasses import dataclass

from argtree import arg, build_parser, command, parse


@command(name="leaf", description="Custom subcommand description.")
@dataclass(frozen=True)
class DescribedLeaf:
	"""Leaf docstring, overridden by the command's description kwarg."""

	value: int = arg("--value", default=0)


@dataclass(frozen=True)
class DescribedRoot:
	"""Root docstring."""

	command: DescribedLeaf | None


def test_parser_kwargs_description_overrides_root_docstring() -> None:
	assert build_parser(DescribedRoot, description="CLI override").description == "CLI override"


def test_command_description_kwarg_is_used_for_the_subcommand() -> None:
	parsed = parse(DescribedRoot, ["leaf", "--value", "3"])
	assert isinstance(parsed.command, DescribedLeaf)
	assert parsed.command.value == 3
