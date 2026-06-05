import argparse
from dataclasses import dataclass

from typing_extensions import assert_type

from argtree import add_arguments, build_parser, from_namespace, parse


class Loud(argparse.ArgumentParser):
	def format_help(self) -> str:
		return "LOUD: " + super().format_help()


@dataclass(frozen=True)
class Leaf:
	value: int = 0


@dataclass(frozen=True)
class Root:
	n: int = 0


@dataclass(frozen=True)
class WithSub:
	command: Leaf | None = None


def test_build_parser_returns_instance_of_subclass() -> None:
	parser = build_parser(Root, parser_class=Loud)
	assert isinstance(parser, Loud)


def test_build_parser_preserves_subclass_override() -> None:
	parser = build_parser(Root, parser_class=Loud)
	assert parser.format_help().startswith("LOUD: ")


def test_parse_with_parser_class_returns_typed_result() -> None:
	result = parse(Root, ["--n", "5"], parser_class=Loud)
	assert result == Root(n=5)


def test_add_arguments_populates_existing_parser() -> None:
	parser = argparse.ArgumentParser()
	add_arguments(parser, Root)
	assert from_namespace(Root, parser.parse_args(["--n", "9"])) == Root(n=9)


def test_add_arguments_leaves_existing_description_untouched() -> None:
	parser = argparse.ArgumentParser(description="kept")
	add_arguments(parser, Root)
	assert parser.description == "kept"


def test_add_arguments_with_subcommand_union() -> None:
	parser = argparse.ArgumentParser()
	add_arguments(parser, WithSub)
	parsed = from_namespace(WithSub, parser.parse_args(["leaf", "--value", "2"]))
	assert parsed == WithSub(command=Leaf(value=2))
	assert from_namespace(WithSub, parser.parse_args([])) == WithSub(command=None)


def test_default_build_parser_is_plain_argument_parser() -> None:
	parser = build_parser(Root)
	assert type(parser) is argparse.ArgumentParser


def test_static_typing_of_parser_class() -> None:
	assert_type(build_parser(Root, parser_class=Loud), Loud)
	assert_type(build_parser(Root), argparse.ArgumentParser)
