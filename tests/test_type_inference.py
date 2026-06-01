import enum
from dataclasses import dataclass, field
from typing import Literal

import pytest

from argtree import ConfigError, arg, build_parser, from_namespace, parse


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


def test_user_supplied_dest_is_rejected() -> None:
	# dest is internal/path-namespaced; honoring a user dest would silently collide
	# across sibling and nested fields (the namespacing exists to prevent that).
	with pytest.raises(ConfigError, match="dest= is reserved"):
		parse(ExplicitDest, ["--value", "5"])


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


@dataclass
class OptionalList:
	xs: list[int] | None = arg("--xs")


def test_optional_list_defaults_to_none_not_empty() -> None:
	assert parse(OptionalList, []).xs is None
	assert parse(OptionalList, ["--xs", "1", "2"]).xs == [1, 2]


@dataclass
class TristateBool:
	f: bool | None = None


def test_optional_bool_is_tristate() -> None:
	assert parse(TristateBool, []).f is None
	assert parse(TristateBool, ["--f"]).f is True
	assert parse(TristateBool, ["--no-f"]).f is False


@dataclass
class Counter:
	v: int = arg("-v", action="count")


def test_count_without_default_is_zero() -> None:
	assert parse(Counter, []).v == 0
	assert parse(Counter, ["-vvv"]).v == 3


@dataclass
class StoreConst:
	mode: str | None = arg("--fast", action="store_const", const="fast")


def test_store_const_is_optional_not_required() -> None:
	assert parse(StoreConst, []).mode is None
	assert parse(StoreConst, ["--fast"]).mode == "fast"


@dataclass
class MixedLiteral:
	level: Literal[0, "auto"] = arg("--level", default="auto")


def test_mixed_type_literal_round_trips() -> None:
	assert parse(MixedLiteral, ["--level", "0"]).level == 0
	assert parse(MixedLiteral, ["--level", "auto"]).level == "auto"
	with pytest.raises(SystemExit):
		parse(MixedLiteral, ["--level", "nope"])


@dataclass
class TypedLiteral:
	mode: Literal["a", "b"] = arg("--mode", type=str, default="a")


def test_literal_with_user_type_keeps_choices() -> None:
	assert parse(TypedLiteral, ["--mode", "b"]).mode == "b"


@dataclass
class AppendInts:
	items: list[int] = arg("--item", action="append")


def test_append_list_infers_element_type() -> None:
	assert parse(AppendInts, ["--item", "1", "--item", "2"]).items == [1, 2]


@dataclass
class AppendLiterals:
	nums: list[Literal[1, 2, 3]] = arg("--n", action="append")


def test_append_list_of_literal_converts_and_constrains() -> None:
	assert parse(AppendLiterals, ["--n", "1", "--n", "3"]).nums == [1, 3]
	with pytest.raises(SystemExit):
		parse(AppendLiterals, ["--n", "9"])


@dataclass
class ReusedDefaults:
	items: list[int] = arg("--items")


def test_inferred_list_default_is_not_shared_across_parses() -> None:
	parser = build_parser(ReusedDefaults)
	first = from_namespace(ReusedDefaults, parser.parse_args([]))
	first.items.append(42)
	second = from_namespace(ReusedDefaults, parser.parse_args([]))
	assert second.items == []


@dataclass
class ExclusiveValues:
	a: int = arg("--a", group="m", exclusive=True)
	b: int = arg("--b", group="m", exclusive=True)


def test_value_field_in_exclusive_group_is_not_required() -> None:
	build_parser(ExclusiveValues)  # must not raise "mutually exclusive must be optional"
	assert parse(ExclusiveValues, ["--a", "5"]).a == 5


@dataclass
class PositionalChoice:
	mode: Literal["a", "b", "c"] = arg(positional=True)


def test_positional_literal_shows_choices_in_usage() -> None:
	assert "{a,b,c}" in build_parser(PositionalChoice).format_usage()
	assert parse(PositionalChoice, ["b"]).mode == "b"
