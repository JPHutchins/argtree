import enum
from dataclasses import dataclass, field
from typing import Literal

import pytest

from argtree import arg, parse


class Color(enum.Enum):
	red = 1
	green = 2


@dataclass
class Enums:
	color: Color = arg("--color", default=Color.red)


def test_enum_is_parsed_by_member_name() -> None:
	assert parse(Enums, ["--color", "green"]).color is Color.green
	assert parse(Enums, []).color is Color.red


def test_invalid_enum_name_is_rejected() -> None:
	with pytest.raises(SystemExit):
		parse(Enums, ["--color", "blue"])


@dataclass
class Tuples:
	coords: tuple[int, ...] = arg("--coords", default=())
	pair: tuple[int, int] = arg("--pair", default=(0, 0))


def test_variadic_and_fixed_tuples_coerce_from_lists() -> None:
	parsed = parse(Tuples, ["--coords", "1", "2", "3", "--pair", "4", "5"])
	assert (parsed.coords, parsed.pair) == ((1, 2, 3), (4, 5))


def test_tuple_defaults_are_returned_when_omitted() -> None:
	parsed = parse(Tuples, [])
	assert (parsed.coords, parsed.pair) == ((), (0, 0))


@dataclass
class ListLiteral:
	modes: list[Literal["a", "b"]] = arg("--mode")


def test_list_of_literal_constrains_choices() -> None:
	assert parse(ListLiteral, ["--mode", "a", "b", "a"]).modes == ["a", "b", "a"]
	with pytest.raises(SystemExit):
		parse(ListLiteral, ["--mode", "z"])


@dataclass
class Opaque:
	value: int | str = arg("--value", type=int, default=0)


def test_opaque_union_uses_user_supplied_type() -> None:
	assert parse(Opaque, ["--value", "7"]).value == 7


@dataclass
class ExplicitChoices:
	mode: Literal["a", "b"] = arg("--mode", choices=["a", "b", "c"], default="a")


def test_user_choices_override_inferred_literal_choices() -> None:
	mode: str = parse(ExplicitChoices, ["--mode", "c"]).mode
	assert mode == "c"


@dataclass
class ExplicitDest:
	value: int = arg("--value", dest="renamed", default=0)


def test_user_supplied_dest_is_honored() -> None:
	assert parse(ExplicitDest, ["--value", "5"]).value == 5


@dataclass
class FactoryDefault:
	items: list[int] = field(default_factory=lambda: [9])


def test_dataclass_default_factory_is_used() -> None:
	assert parse(FactoryDefault, []).items == [9]
	assert parse(FactoryDefault, ["--items", "1", "2"]).items == [1, 2]


@dataclass
class EnumOverride:
	color: Color = arg("--color", type=lambda name: Color[name], metavar="COLOR", default=Color.red)


def test_user_type_and_metavar_override_enum_inference() -> None:
	assert parse(EnumOverride, ["--color", "green"]).color is Color.green


@dataclass
class TupleOverride:
	variadic: tuple[int, ...] = arg("--variadic", nargs="+", default=(0,))
	fixed: tuple[int, int] = arg("--fixed", nargs=2, default=(0, 0))


def test_user_nargs_overrides_tuple_inference() -> None:
	parsed = parse(TupleOverride, ["--variadic", "1", "2", "--fixed", "3", "4"])
	assert (parsed.variadic, parsed.fixed) == ((1, 2), (3, 4))
