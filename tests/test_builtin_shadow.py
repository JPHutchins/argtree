from __future__ import annotations

from dataclasses import dataclass

import pytest

from argtree import ConfigError, arg, build_parser


def test_field_shadowing_builtin_used_as_type_raises_config_error() -> None:
	@dataclass
	class C:
		verbose: int = arg("--verbose", default=0)
		list: bool = arg("--list")
		matrix: list[str] = arg(positional=True)  # type: ignore[valid-type]

	with pytest.raises(ConfigError, match=r"'list' shadows builtin `list`.*field 'matrix'"):
		build_parser(C)


def test_non_shadow_type_error_propagates_unchanged() -> None:
	@dataclass
	class C:
		pass

	C.__annotations__ = {"x": "DoesNotExist"}

	with pytest.raises(NameError):
		build_parser(C)


def test_builtin_name_only_inside_a_string_literal_is_not_misattributed() -> None:
	@dataclass
	class C:
		pass

	C.__annotations__ = {"x": "DoesNotExist", "all": "bool", "y": "Literal['all']"}

	with pytest.raises(NameError):
		build_parser(C)


def test_non_string_annotation_does_not_crash_diagnosis() -> None:
	@dataclass
	class C:
		pass

	C.__annotations__ = {"list": int, "x": "DoesNotExist"}

	with pytest.raises(NameError):
		build_parser(C)
