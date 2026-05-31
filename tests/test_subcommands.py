from dataclasses import dataclass

import pytest

from argtree import ConfigError, arg, build_parser, parse


@dataclass(frozen=True)
class Leaf:
	value: int = arg("--value", default=0)


@dataclass(frozen=True)
class OptionalRoot:
	command: Leaf | None


def test_optional_subcommand_can_be_chosen() -> None:
	parsed = parse(OptionalRoot, ["leaf", "--value", "5"])
	assert isinstance(parsed.command, Leaf)
	assert parsed.command.value == 5


def test_optional_subcommand_omitted_is_none() -> None:
	assert parse(OptionalRoot, []).command is None


@dataclass(frozen=True)
class Alpha:
	a: int = arg("--a", default=0)


@dataclass(frozen=True)
class Beta:
	b: int = arg("--b", default=0)


@dataclass(frozen=True)
class NoneInMiddle:
	command: Alpha | None | Beta


def test_member_after_none_in_the_union_is_found() -> None:
	parsed = parse(NoneInMiddle, ["beta", "--b", "3"])
	assert isinstance(parsed.command, Beta)
	assert parsed.command.b == 3


@dataclass(frozen=True)
class TwoSlots:
	first: Alpha | None
	second: Beta | None


def test_two_subcommand_slots_is_a_config_error() -> None:
	with pytest.raises(ConfigError, match="two subcommand"):
		build_parser(TwoSlots)
