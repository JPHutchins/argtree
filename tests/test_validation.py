from dataclasses import dataclass
from typing import Literal

import pytest

from argtree import ConfigError, arg, build_parser, command


def test_bool_positional_is_rejected() -> None:
	@dataclass
	class C:
		flag: bool = arg(positional=True)

	with pytest.raises(ConfigError, match="can't be positional"):
		build_parser(C)


def test_append_on_scalar_is_rejected() -> None:
	@dataclass
	class C:
		item: str = arg("--item", action="append")

	with pytest.raises(ConfigError, match="accumulates into a list"):
		build_parser(C)


def test_list_with_single_value_nargs_is_rejected() -> None:
	@dataclass
	class C:
		xs: list[int] = arg("--xs", nargs="?")

	with pytest.raises(ConfigError, match="nargs='\\?'"):
		build_parser(C)


def test_inconsistent_group_flags_are_rejected() -> None:
	@dataclass
	class C:
		a: int = arg("--a", group="g", exclusive=True, default=0)
		b: int = arg("--b", group="g", exclusive=True, group_required=True, default=0)

	with pytest.raises(ConfigError, match="inconsistent exclusive/group_required"):
		build_parser(C)


def test_required_subcommand_with_default_is_rejected() -> None:
	@dataclass
	class A: ...

	@dataclass
	class B: ...

	@dataclass
	class Root:
		command: A | B = arg(default=None)

	with pytest.raises(ConfigError, match="can't take a default"):
		build_parser(Root)


def test_subcommand_name_alias_collision_is_rejected() -> None:
	@command(name="add")
	@dataclass
	class A: ...

	@command(name="rm", aliases=["add"])
	@dataclass
	class B: ...

	@dataclass
	class Root:
		command: A | B

	with pytest.raises(ConfigError, match="used by both"):
		build_parser(Root)


def test_unsupported_container_is_rejected() -> None:
	@dataclass
	class C:
		tags: set[str] = arg("--tags")

	with pytest.raises(ConfigError, match="unsupported type"):
		build_parser(C)


def test_bool_inside_container_is_rejected() -> None:
	@dataclass
	class C:
		flags: list[bool] = arg("--flags")

	with pytest.raises(ConfigError, match="bool inside a list"):
		build_parser(C)


def test_bool_literal_is_rejected() -> None:
	@dataclass
	class C:
		flag: Literal[True, False] = arg("--flag", default=False)

	with pytest.raises(ConfigError, match="Literal of bools"):
		build_parser(C)


def test_both_annotation_and_default_markers_are_rejected() -> None:
	from typing import Annotated

	@dataclass
	class C:
		x: Annotated[int, arg("-x")] = arg("--ex", default=0)

	with pytest.raises(ConfigError, match="both the annotation and the default"):
		build_parser(C)
