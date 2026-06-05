"""argtree — typed, declarative, *faithful* argparse.

A command is a ``NamedTuple`` or a (frozen) ``@dataclass``. Each field is one
``argparse`` argument. A field whose type is a ``Union`` of command types is a
subcommand slot — the recursive part of the tree. :func:`parse` builds a real
:class:`argparse.ArgumentParser`, parses, and reconstructs the flat
:class:`argparse.Namespace` back into the typed tree so you can ``match``/``case``
on it.

Philosophy: *nothing more, nothing less than argparse*. The declared **type**
drives the result shape; the :func:`arg` marker carries the literal
``add_argument`` kwargs — no reinvented DSL. There is no routing, dispatch, or
handler binding: you get data, you decide.

The complete worked example below runs under ``pytest --doctest-modules``. It
does not use ``from __future__ import annotations`` so that the command classes
defined inside the doctest are resolvable by value (a doctest's classes are not
importable by name, which string annotations would require):

    >>> from typing import Literal, NamedTuple
    >>>
    >>> class Add(NamedTuple):
    ...     "Add file contents to the index."
    ...     paths: list[str] = arg(positional=True)
    ...     all: bool = arg("-A", "--all")
    >>>
    >>> class Commit(NamedTuple):
    ...     "Record changes to the repository."
    ...     message: str = arg("-m", "--message")
    ...     amend: bool = False
    ...     sign: Literal["off", "on"] = "off"
    >>>
    >>> class Git(NamedTuple):
    ...     "the stupid content tracker"
    ...     command: Add | Commit
    ...     verbose: int = arg("-v", action="count", default=0)
    >>>
    >>> parse(Git, ["-vv", "commit", "-m", "wip", "--amend"])
    Git(command=Commit(message='wip', amend=True, sign='off'), verbose=2)
    >>> parse(Git, ["add", "-A", "src", "tests"])
    Git(command=Add(paths=['src', 'tests'], all=True), verbose=0)

The static type and the runtime value always agree, so ``match`` narrows cleanly:

    >>> git = parse(Git, ["add", "."])
    >>> match git.command:
    ...     case Add(paths=paths):
    ...         print("add", paths)
    ...     case Commit(message=message):
    ...         print("commit", message)
    add ['.']
"""

import argparse
import ast
import builtins
import dataclasses
import enum
import inspect
import re
import types
from collections.abc import Callable, Iterable, MutableSequence, Sequence
from typing import (
	Annotated,
	Any,
	Literal,
	NamedTuple,
	TypeVar,
	Union,
	cast,
	get_args,
	get_origin,
	get_type_hints,
	overload,
)

_T = TypeVar("_T")
_C = TypeVar("_C", bound=type)
_P = TypeVar("_P", bound=argparse.ArgumentParser)

_MISSING: Any = object()
"""Sentinel: the field declares no default at all."""

_UNSET: Any = object()
"""Sentinel: ``arg(default=...)`` was not supplied."""

_OPAQUE: Any = object()
"""Sentinel: a user-typed union whose argparse mapping is left to the user."""

_BOOL_OPTIONAL = argparse.BooleanOptionalAction

_FLAGLIKE_ACTIONS = frozenset(
	{
		"store_true",
		"store_false",
		"store_const",
		"append_const",
		_BOOL_OPTIONAL,
		"count",
		"help",
		"version",
	}
)
"""Actions whose argument consumes no value from ``argv``."""

_LIST_PRODUCING_ACTIONS = frozenset({"append", "append_const", "extend"})
"""Actions that accumulate into a ``list``; the field must be declared ``list[...]``."""


class ConfigError(TypeError):
	"""The declared types/markers cannot be expressed in argparse.

	>>> raise ConfigError("nope")
	Traceback (most recent call last):
	    ...
	argtree.ConfigError: nope
	>>> issubclass(ConfigError, TypeError)
	True
	"""


@dataclasses.dataclass(frozen=True, eq=False)
class _Arg:
	"""Marker produced by :func:`arg`.

	``eq=False`` keeps the inherited identity hash so the marker is hashable
	regardless of its (possibly unhashable) ``kwargs`` dict — it may be embedded
	in ``Annotated[...]``, which some tooling hashes.

	>>> a = _Arg(("-v", "--verbose"), kwargs={"action": "count"})
	>>> a.flags, a.kwargs
	(('-v', '--verbose'), {'action': 'count'})
	>>> hash(a) == hash(a)
	True
	"""

	flags: tuple[str, ...] = ()
	positional: bool = False
	group: str | None = None
	exclusive: bool = False
	group_required: bool = False
	default: Any = _UNSET
	kwargs: dict[str, Any] = dataclasses.field(default_factory=dict[str, Any])


def arg(
	*flags: str,
	action: str | type[argparse.Action] | None = None,
	nargs: int | str | None = None,
	const: Any = _UNSET,
	default: Any = _UNSET,
	type: Callable[[str], Any] | None = None,
	choices: Iterable[Any] | None = None,
	required: bool | None = None,
	help: str | None = None,
	metavar: str | tuple[str, ...] | None = None,
	dest: str | None = None,
	version: str | None = None,
	positional: bool = False,
	group: str | None = None,
	exclusive: bool = False,
	group_required: bool = False,
	**kwargs: Any,
) -> Any:
	"""Attach argparse config to a field; usable as a default or inside ``Annotated``.

	``*flags`` are the literal ``add_argument`` name-or-flags (``"-v"``,
	``"--verbose"``, or a bare name for a positional); omit them to derive
	``--field-name``. The keyword parameters are argparse's own standard
	``add_argument`` arguments, surfaced explicitly so they are discoverable and
	type-checked rather than hidden behind ``**kwargs``. A keyword left at its
	sentinel default (``None``, or unset for ``const``/``default``) is not
	forwarded, so argtree's type-driven inference still applies. ``**kwargs``
	remains as an escape hatch for custom :class:`argparse.Action` subclasses
	that take extra keywords.

	Returns ``Any`` so that ``field: int = arg(...)`` type-checks.

	>>> arg("-v", "--verbose", action="count").flags
	('-v', '--verbose')
	>>> arg("-n", type=int, metavar="N").kwargs
	{'type': <class 'int'>, 'metavar': 'N'}
	>>> arg("-x", action="store_const", const=5).kwargs
	{'action': 'store_const', 'const': 5}
	>>> arg(positional=True, default=3).positional, arg(positional=True, default=3).default
	(True, 3)
	>>> sorted(arg(choices=("a", "b"), required=False).kwargs)
	['choices', 'required']

	Unset standard keywords are omitted entirely, leaving inference free:

	>>> arg("--name").kwargs
	{}

	The keyword parameters mirror :meth:`argparse.ArgumentParser.add_argument`
	(https://docs.python.org/3/library/argparse.html#the-add-argument-method):

	:param flags: ``add_argument`` name-or-flags (``"-v"``, ``"--verbose"``, or a
		bare positional name); omit to derive ``--field-name``.
	:param action: How the value is stored — ``"store_true"``, ``"store_false"``,
		``"count"``, ``"append"``, ``"store_const"``, ... or an
		:class:`argparse.Action` subclass.
	:param nargs: Number of values to consume: an int, ``"?"``, ``"*"``, or ``"+"``.
	:param const: Constant for ``store_const`` / ``append_const`` or ``nargs="?"``.
	:param default: Value used when the argument is absent.
	:param type: Callable converting the argument string (``int``, ``Path``,
		``argparse.FileType("r")``, ...).
	:param choices: Container the value is restricted to.
	:param required: Whether an optional must be given; argtree infers this for
		value arguments that lack a default.
	:param help: One-line description shown in ``--help``.
	:param metavar: Display name for the value in usage and help.
	:param dest: Reserved — argtree derives an internal, path-namespaced dest and
		reconstructs by field name; supplying ``dest`` raises :class:`ConfigError`.
	:param version: Version string for ``action="version"``.
	:param positional: Treat the argument as positional without a bare-name flag.
	:param group: Argument-group name to place the argument in.
	:param exclusive: Make ``group`` a mutually-exclusive group.
	:param group_required: Require exactly one argument from the exclusive ``group``.
	:param kwargs: Further keywords passed verbatim to ``add_argument``.
	"""
	standard: dict[str, Any] = {
		"action": action,
		"nargs": nargs,
		"type": type,
		"choices": choices,
		"required": required,
		"help": help,
		"metavar": metavar,
		"dest": dest,
		"version": version,
	}
	merged: dict[str, Any] = {k: v for k, v in standard.items() if v is not None}
	if const is not _UNSET:
		merged["const"] = const
	merged.update(kwargs)
	return _Arg(tuple(flags), positional, group, exclusive, group_required, default, merged)


class _CommandCfg(NamedTuple):
	"""Raw per-command overrides recorded by the :func:`command` decorator."""

	name: str | None
	aliases: tuple[str, ...]
	help: str | None
	parser_kwargs: dict[str, Any]


class _Command(NamedTuple):
	"""A fully resolved command identity (``name`` always present)."""

	name: str
	aliases: tuple[str, ...]
	help: str | None
	parser_kwargs: dict[str, Any]


_COMMAND_CFGS: dict[type, _CommandCfg] = {}
"""Per-class overrides from :func:`command`; a registry avoids mutating user classes."""


def command(
	*,
	name: str | None = None,
	aliases: Sequence[str] = (),
	help: str | None = None,
	**parser_kwargs: Any,
) -> Callable[[_C], _C]:
	"""Override a subcommand's name/aliases/help and any ``add_parser`` kwargs.

	Without it the name is the class name kebab-cased and the help is the
	docstring's first line (see :func:`_command_config`). The decorator is
	generic so it returns the class unchanged to the type checker — decorating a
	command must not erase its type or ``match`` narrowing would break.

	>>> @command(name="rm", aliases=["remove"])
	... class Drop:
	...     pass
	>>> _command_config(Drop).name, _command_config(Drop).aliases
	('rm', ('remove',))
	"""

	def deco(cls: _C) -> _C:
		_COMMAND_CFGS[cls] = _CommandCfg(name, tuple(aliases), help, parser_kwargs)
		return cls

	return deco


class _Spec(NamedTuple):
	"""One field of a command, normalized across dataclass and NamedTuple."""

	name: str
	type: Any
	meta: _Arg | None
	has_default: bool
	default: Any


def _unwrap_annotated(ann: Any) -> tuple[Any, _Arg | None]:
	"""Split ``Annotated[T, arg(...)]`` into ``(T, marker)``; pass anything else through.

	>>> _unwrap_annotated(int)
	(<class 'int'>, None)
	>>> base, meta = _unwrap_annotated(Annotated[int, arg("-n")])
	>>> base, meta.flags
	(<class 'int'>, ('-n',))
	"""
	if get_origin(ann) is Annotated:
		base, *extras = get_args(ann)
		return base, next((e for e in extras if isinstance(e, _Arg)), None)
	return ann, None


def _mk_spec(name: str, base: Any, ann_meta: _Arg | None, raw_default: Any) -> _Spec:
	"""Combine an annotation, its ``Annotated`` marker, and a default slot into a :class:`_Spec`.

	An ``arg(...)`` used in the default slot supplies the marker (and its
	``default=``) when the annotation carries none.

	>>> _mk_spec("x", int, None, 5)
	_Spec(name='x', type=<class 'int'>, meta=None, has_default=True, default=5)
	>>> _mk_spec("x", int, None, arg("-x", default=7)).default
	7
	>>> _mk_spec("x", int, None, _MISSING).has_default
	False
	>>> _mk_spec("x", int, arg("-x"), arg("--ex", default=7))
	Traceback (most recent call last):
	    ...
	argtree.ConfigError: 'x': arg(...) given in both the annotation and the default; use one.
	"""
	if ann_meta is not None and isinstance(raw_default, _Arg):
		raise ConfigError(
			f"{name!r}: arg(...) given in both the annotation and the default; use one."
		)
	meta: _Arg | None
	if isinstance(raw_default, _Arg):
		meta, default = raw_default, raw_default.default
	else:
		meta, default = ann_meta, raw_default
	has_default = default is not _MISSING and default is not _UNSET
	return _Spec(name, base, meta, has_default, default if has_default else None)


def _annotation_names(ann: Any) -> frozenset[str]:
	"""Return the identifier names an annotation references, ignoring string literals.

	Parsing the annotation (rather than substring-scanning its text) means a builtin
	name that merely appears inside a string literal — ``Literal["list"]`` — is not
	mistaken for a use of that type. A non-string or unparseable annotation yields no
	names, leaving any original error to stand.

	>>> sorted(_annotation_names("list[str]"))
	['list', 'str']
	>>> _annotation_names("Literal['list']")
	frozenset({'Literal'})
	>>> _annotation_names(int)
	frozenset()
	"""
	try:
		return frozenset(
			node.id for node in ast.walk(ast.parse(ann, mode="eval")) if isinstance(node, ast.Name)
		)
	except (SyntaxError, TypeError, ValueError):
		return frozenset()


def _builtin_shadow_error(cls: type[Any]) -> ConfigError | None:
	"""Diagnose a field whose name shadows a builtin used as a type by another field.

	Returns the :class:`ConfigError` to raise, or ``None`` when no builtin-shadow
	cause can be identified (so the original error stands).

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class Shadow:
	...     list: "bool" = arg("--list")
	...     matrix: "list[str]" = arg(positional=True)
	>>> print(_builtin_shadow_error(Shadow))
	field 'list' shadows builtin `list`, which is used as a type by field 'matrix'; ...
	>>> @dataclass
	... class Clean:
	...     count: "int" = arg("--count", default=0)
	>>> _builtin_shadow_error(Clean) is None
	True
	"""
	raw: dict[str, Any] = getattr(cls, "__annotations__", {})
	shadows = frozenset(n for n in raw if hasattr(builtins, n))
	for using, ann in raw.items():
		culprit = next((n for n in shadows if n in _annotation_names(ann)), None)
		if culprit is not None:
			return ConfigError(
				f"field {culprit!r} shadows builtin `{culprit}`, which is used as a type "
				f"by field {using!r}; rename the field (e.g. {culprit}_ — the flag name is "
				f"unaffected if it is set explicitly via arg(...))."
			)
	return None


def _field_specs(cls: type[Any]) -> list[_Spec]:
	"""Normalize a dataclass or NamedTuple into ordered :class:`_Spec` fields.

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class C:
	...     a: int
	...     b: str = "z"
	>>> [(s.name, s.has_default, s.default) for s in _field_specs(C)]
	[('a', False, None), ('b', True, 'z')]
	>>> class N(NamedTuple):
	...     a: int
	...     b: str = "z"
	>>> [(s.name, s.has_default) for s in _field_specs(N)]
	[('a', False), ('b', True)]
	>>> _field_specs(int)
	Traceback (most recent call last):
	    ...
	argtree.ConfigError: ... must be a @dataclass or a NamedTuple
	"""
	try:
		hints = get_type_hints(cls, include_extras=True)
	except Exception as exc:
		if (err := _builtin_shadow_error(cls)) is not None:
			raise err from exc
		raise
	if dataclasses.is_dataclass(cls):
		return [
			_mk_spec(f.name, *_unwrap_annotated(hints.get(f.name, f.type)), _dataclass_default(f))
			for f in dataclasses.fields(cls)
		]
	if not isinstance(getattr(cls, "_fields", None), tuple):
		raise ConfigError(f"{cls!r} must be a @dataclass or a NamedTuple")
	names: tuple[str, ...] = cls._fields
	defaults: dict[str, Any] = getattr(cls, "_field_defaults", {})
	return [
		_mk_spec(n, *_unwrap_annotated(hints.get(n, Any)), defaults.get(n, _MISSING)) for n in names
	]


def _dataclass_default(f: dataclasses.Field[Any]) -> Any:
	"""Return the default value of a dataclass field, or ``_MISSING`` if it has none.

	>>> from dataclasses import dataclass, fields
	>>> @dataclass
	... class C:
	...     a: int
	...     b: list[int] = arg(positional=True)
	>>> a, b = fields(C)
	>>> _dataclass_default(a) is _MISSING, isinstance(_dataclass_default(b), _Arg)
	(True, True)
	"""
	if f.default is not dataclasses.MISSING:
		return f.default
	if f.default_factory is not dataclasses.MISSING:
		return f.default_factory()
	return _MISSING


def _is_node(t: Any) -> bool:
	"""Whether ``t`` is a command type — a dataclass or a NamedTuple class.

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class C: ...
	>>> _is_node(C), _is_node(int), _is_node("x")
	(True, False, False)
	"""
	is_namedtuple = isinstance(getattr(t, "_fields", None), tuple)
	return isinstance(t, type) and (dataclasses.is_dataclass(t) or is_namedtuple)


def _union_args(t: Any) -> tuple[Any, ...] | None:
	"""Return ``t``'s members if it is a union (``X | Y`` or ``Union[...]``), else ``None``.

	>>> _union_args(int | None)
	(<class 'int'>, <class 'NoneType'>)
	>>> _union_args(int) is None
	True
	"""
	return get_args(t) if get_origin(t) in (Union, types.UnionType) else None


def _is_subcommand_union(base: Any) -> bool:
	"""Whether ``base`` is a ``Union`` of command types (the subcommand slot).

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class A: ...
	>>> @dataclass
	... class B: ...
	>>> _is_subcommand_union(A | B), _is_subcommand_union(A | None)
	(True, True)
	>>> _is_subcommand_union(int | None), _is_subcommand_union(int)
	(False, False)
	"""
	if (args := _union_args(base)) is None:
		return False
	members = [a for a in args if a is not type(None)]
	return len(members) >= 1 and all(_is_node(m) for m in members)


def _is_literal(t: Any) -> bool:
	"""Whether ``t`` is a ``Literal[...]``.

	>>> _is_literal(Literal["a", "b"]), _is_literal(str)
	(True, False)
	"""
	return get_origin(t) is Literal


def _default_name(cls: type) -> str:
	"""Kebab-case a class name for use as a subcommand name, keeping acronyms whole.

	>>> class RemoteAdd: ...
	>>> _default_name(RemoteAdd)
	'remote-add'
	>>> class HTTPServer: ...
	>>> _default_name(HTTPServer)
	'http-server'
	>>> class ParseHTML: ...
	>>> _default_name(ParseHTML)
	'parse-html'
	"""
	spaced = re.sub(r"(.)([A-Z][a-z]+)", r"\1-\2", cls.__name__)
	return re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", spaced).lower()


def _first_line(doc: str | None) -> str | None:
	r"""Return the first non-blank line of a docstring, dedented (``None`` if empty).

	>>> _first_line("  Summary line.\n\n  Details.")
	'Summary line.'
	>>> _first_line("") is None, _first_line(None) is None
	(True, True)
	"""
	if not doc:
		return None
	return next((s for line in inspect.cleandoc(doc).splitlines() if (s := line.strip())), None)


def _command_config(cls: type) -> _Command:
	"""Resolve a command's identity, filling name from the class and help from its docstring.

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class CleanUp:
	...     "Remove stale files."
	>>> _command_config(CleanUp)
	_Command(name='clean-up', aliases=(), help='Remove stale files.', parser_kwargs={})
	"""
	cfg = _COMMAND_CFGS.get(cls) or _CommandCfg(None, (), None, {})
	return _Command(
		cfg.name or _default_name(cls),
		cfg.aliases,
		cfg.help if cfg.help is not None else _first_line(getattr(cls, "__doc__", None)),
		cfg.parser_kwargs,
	)


def _member_by_name(base: Any, chosen: str) -> Any:
	"""Find the union member whose resolved name or alias equals ``chosen``.

	>>> from dataclasses import dataclass
	>>> @command(name="add")
	... @dataclass
	... class Add: ...
	>>> @command(name="remove", aliases=["rm"])
	... @dataclass
	... class Remove: ...
	>>> _member_by_name(Add | Remove, "rm") is Remove
	True
	>>> _member_by_name(Add | Remove, "nope")
	Traceback (most recent call last):
	    ...
	argtree.ConfigError: no subcommand member matches 'nope' ...
	"""
	for member in get_args(base):
		if member is type(None):
			continue
		cfg = _command_config(member)
		if chosen == cfg.name or chosen in cfg.aliases:
			return member
	raise ConfigError(f"no subcommand member matches {chosen!r} in {base!r}")


def _enum_choice_names(en: type[enum.Enum]) -> str:
	"""Render an enum's member names as argparse's brace-wrapped choice string.

	>>> import enum
	>>> class Color(enum.Enum):
	...     red = 1
	...     green = 2
	>>> _enum_choice_names(Color)
	'{red,green}'
	"""
	return "{" + ",".join(e.name for e in en) + "}"


def _enum_converter(en: type[enum.Enum]) -> Callable[[str], enum.Enum]:
	"""Build a ``type=`` callable mapping a member *name* to its enum member.

	>>> import enum
	>>> class Color(enum.Enum):
	...     red = 1
	...     green = 2
	>>> convert = _enum_converter(Color)
	>>> convert("green")
	<Color.green: 2>
	>>> convert.__name__
	'Color'
	>>> convert("blue")
	Traceback (most recent call last):
	    ...
	argparse.ArgumentTypeError: invalid choice: 'blue' (choose from {red,green})
	"""

	def convert(s: str) -> enum.Enum:
		try:
			return en[s]
		except KeyError:
			raise argparse.ArgumentTypeError(
				f"invalid choice: {s!r} (choose from {_enum_choice_names(en)})"
			) from None

	convert.__name__ = en.__name__
	return convert


def _literal_converter(values: tuple[Any, ...]) -> Callable[[str], Any]:
	"""Build a ``type=`` callable mapping a token to the ``Literal`` member it spells.

	Used for mixed-type literals (e.g. ``Literal[0, "auto"]``) where a single
	built-in ``type=`` can't cover every member.

	>>> convert = _literal_converter((0, "auto"))
	>>> convert("0"), convert("auto")
	(0, 'auto')
	>>> convert("nope")
	Traceback (most recent call last):
	    ...
	argparse.ArgumentTypeError: invalid choice: 'nope' (choose from 0, 'auto')
	"""
	by_str = {str(v): v for v in values}

	def convert(s: str) -> Any:
		try:
			return by_str[s]
		except KeyError:
			raise argparse.ArgumentTypeError(
				f"invalid choice: {s!r} (choose from {', '.join(map(repr, values))})"
			) from None

	return convert


def _literal_kwargs(values: tuple[Any, ...], name: str, user: frozenset[str]) -> dict[str, Any]:
	"""Infer ``choices`` (and a ``type`` converter) for ``Literal[...]`` values.

	Shared by a scalar ``Literal`` field and a ``list[Literal[...]]`` element, so
	both infer the element converter identically. Homogeneous non-``str`` literals
	use that built-in type; mixed literals use :func:`_literal_converter`; a literal
	of ``bool`` is rejected (``bool('False')`` is ``True``).

	>>> _literal_kwargs(("a", "b"), "x", frozenset())
	{'choices': ['a', 'b']}
	>>> _literal_kwargs((1, 2), "x", frozenset())
	{'choices': [1, 2], 'type': <class 'int'>}
	>>> sorted(_literal_kwargs((0, "auto"), "x", frozenset()))
	['choices', 'type']
	>>> _literal_kwargs((True, False), "x", frozenset())
	Traceback (most recent call last):
	    ...
	argtree.ConfigError: 'x': a Literal of bools can't be parsed from argv ...
	"""
	out: dict[str, Any] = {}
	if "choices" not in user:
		out["choices"] = list(values)
	if "type" in user:
		return out
	elem_types: set[type[Any]] = {type(v) for v in values}
	if len(elem_types) > 1:
		out["type"] = _literal_converter(values)
	elif (only := next(iter(elem_types))) is bool:
		raise ConfigError(
			f"{name!r}: a Literal of bools can't be parsed from argv (bool('False') is "
			f"True); use a bool field or pass arg(type=...)."
		)
	elif only is not str:
		out["type"] = only
	return out


class _Opaque(NamedTuple):
	"""A user-typed union; argtree infers nothing and the user's kwargs stand."""


class _BoolFlag(NamedTuple):
	"""A ``bool`` field; ``store_true`` (default ``False``) or ``--x``/``--no-x``."""


class _LiteralChoices(NamedTuple):
	"""A ``Literal[...]`` field; its values become ``choices``."""

	values: tuple[Any, ...]


class _EnumChoice(NamedTuple):
	"""An ``enum.Enum`` field; ``type=`` maps a name to a member."""

	enum_cls: type[enum.Enum]


class _ListField(NamedTuple):
	"""A ``list[X]`` field; ``nargs="*"`` collecting ``X`` values."""

	elem: Any


class _TupleVariadic(NamedTuple):
	"""A ``tuple[X, ...]`` field; ``nargs="*"`` collecting ``X`` values."""

	elem: Any


class _TupleFixed(NamedTuple):
	"""A ``tuple[X, X, X]`` field; ``nargs=N`` collecting ``X`` values."""

	elem: Any
	arity: int


class _Scalar(NamedTuple):
	"""A plain scalar field; ``type=`` is that type unless it is ``str``."""

	py_type: Any


_Shape = (
	_Opaque
	| _BoolFlag
	| _LiteralChoices
	| _EnumChoice
	| _ListField
	| _TupleVariadic
	| _TupleFixed
	| _Scalar
)
"""The argparse shape inferred from a non-subcommand field's type."""


def _resolve_union(base: Any, name: str, user: frozenset[str]) -> tuple[bool, Any]:
	"""Resolve a union annotation to ``(is_optional, inner)`` for shape classification.

	``Optional[X]`` unwraps to ``(True, X)``. A non-optional union is opaque when
	the user supplied ``type=``/``action=`` (their kwargs stand), else a config error.

	>>> _resolve_union(int, "x", frozenset())
	(False, <class 'int'>)
	>>> _resolve_union(int | None, "x", frozenset())
	(True, <class 'int'>)
	>>> _resolve_union(int | str, "x", frozenset({"type"})) == (False, _OPAQUE)
	True
	>>> _resolve_union(int | str, "x", frozenset())
	Traceback (most recent call last):
	    ...
	argtree.ConfigError: 'x': union ...
	"""
	if (args := _union_args(base)) is None:
		return False, base
	members = [a for a in args if a is not type(None)]
	if len(members) == 1 and type(None) in args:
		return True, members[0]
	if "type" in user or "action" in user:
		return False, _OPAQUE
	raise ConfigError(
		f"{name!r}: union {base!r} is neither a subcommand union nor Optional[...] "
		f"and has no single argparse type; pass arg(type=...)."
	)


def _classify(nn: Any, name: str, base: Any, user: frozenset[str] = frozenset()) -> _Shape:
	"""Classify a resolved (non-union) type into its argparse :data:`_Shape`.

	A type argtree can't map (a heterogeneous tuple, or an unsupported container
	such as ``set``/``dict``) is :class:`_Opaque` when the user took control with
	``arg(type=.../nargs=.../action=...)``, otherwise a :class:`ConfigError`.

	>>> _classify(bool, "x", bool)
	_BoolFlag()
	>>> _classify(Literal["a", "b"], "x", Literal["a", "b"])
	_LiteralChoices(values=('a', 'b'))
	>>> _classify(list[int], "x", list[int])
	_ListField(elem=<class 'int'>)
	>>> _classify(tuple[int, ...], "x", tuple[int, ...])
	_TupleVariadic(elem=<class 'int'>)
	>>> _classify(tuple[int, int], "x", tuple[int, int])
	_TupleFixed(elem=<class 'int'>, arity=2)
	>>> _classify(int, "x", int)
	_Scalar(py_type=<class 'int'>)
	>>> _classify(_OPAQUE, "x", int | str)
	_Opaque()
	>>> _classify(tuple[int, str], "x", tuple[int, str])
	Traceback (most recent call last):
	    ...
	argtree.ConfigError: 'x': heterogeneous tuple ...
	>>> _classify(tuple[int, str], "x", tuple[int, str], frozenset({"type"}))
	_Opaque()
	>>> _classify(set[int], "x", set[int])
	Traceback (most recent call last):
	    ...
	argtree.ConfigError: 'x': unsupported type ...
	>>> _classify(set[int], "x", set[int], frozenset({"type"}))
	_Opaque()
	"""
	if nn is _OPAQUE:
		return _Opaque()
	if nn is bool:
		return _BoolFlag()
	if _is_literal(nn):
		return _LiteralChoices(get_args(nn))
	if isinstance(nn, type) and issubclass(nn, enum.Enum):
		return _EnumChoice(nn)
	origin, targ = get_origin(nn), get_args(nn)
	if origin in (list, Sequence, MutableSequence):
		return _ListField(targ[0] if targ else str)
	if origin is tuple:
		if len(targ) == 2 and targ[1] is Ellipsis:
			return _TupleVariadic(targ[0])
		if targ and all(t == targ[0] for t in targ):
			return _TupleFixed(targ[0], len(targ))
		if user & {"type", "nargs", "action"}:
			return _Opaque()
		raise ConfigError(
			f"{name!r}: heterogeneous tuple {base!r} can't map to one argparse "
			f"argument (a single type= applies to all values). Pass arg(type=..., nargs=...) "
			f"or split into separate fields."
		)
	if origin is not None:
		if user & {"type", "nargs", "action"}:
			return _Opaque()
		raise ConfigError(
			f"{name!r}: unsupported type {base!r}; argtree maps scalars, bool, Literal, "
			f"Enum, list, and tuple. Pass arg(type=..., nargs=...) for custom parsing."
		)
	return _Scalar(nn)


def _typed_elem(elem: Any, name: str, user: frozenset[str]) -> dict[str, Any]:
	"""``{"type": elem}`` when ``elem`` is a concrete non-``str`` type the user hasn't typed.

	>>> _typed_elem(int, "x", frozenset())
	{'type': <class 'int'>}
	>>> _typed_elem(str, "x", frozenset())
	{}
	>>> _typed_elem(int, "x", frozenset({"type"}))
	{}
	>>> _typed_elem(bool, "x", frozenset())
	Traceback (most recent call last):
	    ...
	argtree.ConfigError: 'x': bool inside a list/tuple can't be parsed from argv ...
	"""
	if "type" in user:
		return {}
	if elem is bool:
		raise ConfigError(
			f"{name!r}: bool inside a list/tuple can't be parsed from argv (bool('False') "
			f"is True); pass arg(type=...) with a str->bool converter."
		)
	if isinstance(elem, type) and elem is not str and not _is_literal(elem):
		return {"type": elem}
	return {}


def _infer_kwargs(
	shape: _Shape, spec: _Spec, user: frozenset[str], *, is_optional: bool = False
) -> dict[str, Any]:
	"""Infer the ``add_argument`` kwargs for ``shape``, never overriding ``user`` keys.

	``is_optional`` is true for ``X | None`` fields: a bool then uses
	:class:`~argparse.BooleanOptionalAction` (so ``--no-x`` exists and the value can
	be ``False``), and a list does not get the ``default=[]`` that would shadow the
	declared ``None``.

	>>> spec = _Spec("x", bool, None, False, None)
	>>> _infer_kwargs(_BoolFlag(), spec, frozenset())
	{'action': 'store_true'}
	>>> _infer_kwargs(_BoolFlag(), spec._replace(default=True, has_default=True), frozenset())
	{'action': <class 'argparse.BooleanOptionalAction'>}
	>>> _infer_kwargs(_BoolFlag(), spec, frozenset(), is_optional=True)
	{'action': <class 'argparse.BooleanOptionalAction'>}
	>>> _infer_kwargs(_LiteralChoices(("a", "b")), spec, frozenset())
	{'choices': ['a', 'b']}
	>>> _infer_kwargs(_LiteralChoices((1, 2)), spec, frozenset())
	{'choices': [1, 2], 'type': <class 'int'>}
	>>> _infer_kwargs(_ListField(int), spec, frozenset())
	{'nargs': '*', 'type': <class 'int'>, 'default': []}
	>>> _infer_kwargs(_ListField(int), spec, frozenset(), is_optional=True)
	{'nargs': '*', 'type': <class 'int'>}
	>>> _infer_kwargs(_Scalar(int), spec, frozenset())
	{'type': <class 'int'>}
	>>> _infer_kwargs(_Opaque(), spec, frozenset())
	{}
	"""
	out: dict[str, Any] = {}
	match shape:
		case _Opaque():
			return out
		case _BoolFlag():
			if "action" not in user:
				out["action"] = (
					_BOOL_OPTIONAL if (spec.default is True or is_optional) else "store_true"
				)
			return out
		case _LiteralChoices(values):
			out.update(_literal_kwargs(values, spec.name, user))
			return out
		case _EnumChoice(en):
			if not ({"type", "action"} & user):
				out["type"] = _enum_converter(en)
			if "metavar" not in user:
				out["metavar"] = _enum_choice_names(en)
			return out
		case _ListField(elem):
			if not ({"nargs", "action"} & user):
				out["nargs"] = "*"
			if _is_literal(elem):
				out.update(_literal_kwargs(get_args(elem), spec.name, user))
			else:
				out.update(_typed_elem(elem, spec.name, user))
			if not spec.has_default and "default" not in user and not is_optional:
				out["default"] = []
			return out
		case _TupleVariadic(elem):
			if "nargs" not in user:
				out["nargs"] = "*"
			out.update(_typed_elem(elem, spec.name, user))
			return out
		case _TupleFixed(elem, arity):
			if "nargs" not in user:
				out["nargs"] = arity
			out.update(_typed_elem(elem, spec.name, user))
			return out
		# Exhaustive over _Shape: mypy and pyright enforce a return from every arm,
		# so this final case never falls through. The pragma silences coverage's
		# phantom no-match arc, which it cannot rule out for a closed union.
		case _Scalar(py_type):  # pragma: no branch
			if not ({"type", "action"} & user) and isinstance(py_type, type) and py_type is not str:
				out["type"] = py_type
			return out


_SEP = "\x1f"
"""Invisible separator for internal dests; never shown in help/usage/errors."""


def _sel_dest(path: tuple[str, ...], field: str) -> str:
	r"""Build the dest under which a child stores its chosen subcommand name.

	>>> _sel_dest(("remote",), "command") == "\x1fsel\x1fremote\x1fcommand"
	True
	"""
	return _SEP + "sel" + _SEP + _SEP.join(path) + _SEP + field


def _leaf_dest(path: tuple[str, ...], field: str) -> str:
	r"""Build a path-qualified dest so same-named fields at different depths never collide.

	>>> _leaf_dest((), "verbose") == "arg\x1fverbose"
	True
	>>> _leaf_dest(("remote", "add"), "name") == "arg\x1fremote\x1fadd\x1fname"
	True
	"""
	return _SEP.join(("arg", *path, field))


def _arg_kwargs(
	spec: _Spec, path: tuple[str, ...]
) -> tuple[list[str], dict[str, Any], str | None, bool, bool]:
	r"""Resolve one field into ``(name_or_flags, kwargs, group, exclusive, group_required)``.

	>>> flags, kw, group, excl, req = _arg_kwargs(_Spec("verbose", int, _Arg(("-v",),
	...     kwargs={"action": "count", "default": 0}), True, 0), ())
	>>> flags, kw["action"], kw["default"], kw["dest"]
	(['-v'], 'count', 0, 'arg\x1fverbose')
	>>> flags, kw, *_ = _arg_kwargs(_Spec("message", str, _Arg(("-m", "--message")),
	...     False, None), ())
	>>> flags, kw["required"], kw["metavar"]
	(['-m', '--message'], True, 'MESSAGE')
	>>> flags, kw, *_ = _arg_kwargs(_Spec("paths", list[str], _Arg(positional=True),
	...     False, None), ("add",))
	>>> flags, kw["metavar"], kw["nargs"], kw["default"]
	(['arg\x1fadd\x1fpaths'], 'paths', '*', [])
	"""
	meta = spec.meta
	user_kwargs = dict(meta.kwargs) if meta else {}
	user = frozenset(user_kwargs)
	if "dest" in user:
		raise ConfigError(
			f"{spec.name!r}: dest= is reserved; argtree derives an internal dest and "
			f"reconstructs by field name."
		)
	flags = list(meta.flags) if (meta and meta.flags) else []
	positional = bool(meta and meta.positional) or (bool(flags) and not flags[0].startswith("-"))
	exclusive = bool(meta and meta.exclusive)

	is_optional, resolved = _resolve_union(spec.type, spec.name, user)
	shape = _classify(resolved, spec.name, spec.type, user)
	kw = {**_infer_kwargs(shape, spec, user, is_optional=is_optional), **user_kwargs}

	action = kw.get("action")
	takes_value = action not in _FLAGLIKE_ACTIONS
	if positional and not takes_value:
		raise ConfigError(
			f"{spec.name!r}: action={action!r} consumes no value and can't be positional."
		)
	if action in _LIST_PRODUCING_ACTIONS and not isinstance(shape, (_ListField, _Opaque)):
		raise ConfigError(
			f"{spec.name!r}: action={action!r} accumulates into a list; declare the field "
			f"as list[...]."
		)
	if isinstance(shape, _ListField) and kw.get("nargs") == "?":
		raise ConfigError(
			f"{spec.name!r}: a list field with nargs='?' yields a single value, not a list; "
			f"use nargs='*'/'+', or declare a scalar (optionally X | None)."
		)

	bare_positional_name = next((f for f in flags if not f.startswith("-")), None)
	name_or_flags = flags if flags else ["--" + spec.name.replace("_", "-")]

	if positional:
		if "metavar" not in kw and "choices" not in kw:
			kw["metavar"] = bare_positional_name or spec.name
		name_or_flags = [_leaf_dest(path, spec.name)]
	else:
		kw["dest"] = _leaf_dest(path, spec.name)
		if takes_value and "choices" not in kw and "metavar" not in kw:
			kw["metavar"] = spec.name.upper()

	if spec.has_default and "default" not in user:
		kw["default"] = spec.default
	if is_optional and "default" not in kw:
		kw["default"] = None
	if action == "count" and "default" not in kw:
		kw["default"] = 0
	if (
		not positional
		and not exclusive
		and "required" not in user
		and "default" not in kw
		and not is_optional
		and takes_value
	):
		kw["required"] = True

	return (
		name_or_flags,
		kw,
		meta.group if meta else None,
		exclusive,
		meta.group_required if meta else False,
	)


def _build(parser: argparse.ArgumentParser, cls: type, path: tuple[str, ...]) -> None:
	r"""Add ``cls``'s fields to ``parser``, recursing into the single subcommand slot.

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class C:
	...     n: int = arg("-n")
	>>> p = argparse.ArgumentParser()
	>>> _build(p, C, ())
	>>> p.parse_args(["-n", "5"]).__dict__["arg\x1fn"]
	5
	"""
	groups: dict[str, Any] = {}
	group_cfg: dict[str, tuple[bool, bool]] = {}
	sub: _Spec | None = None
	for spec in _field_specs(cls):
		if _is_subcommand_union(spec.type):
			if sub is not None:
				raise ConfigError(
					f"{cls.__name__}: two subcommand fields ({sub.name!r}, {spec.name!r}); "
					f"argparse allows one subparsers group per command."
				)
			sub = spec
			continue
		flags, kw, gname, exclusive, grequired = _arg_kwargs(spec, path)
		target: Any = parser
		if gname is not None:
			if gname not in groups:
				groups[gname] = (
					parser.add_mutually_exclusive_group(required=grequired)
					if exclusive
					else parser.add_argument_group(gname)
				)
				group_cfg[gname] = (exclusive, grequired)
			elif group_cfg[gname] != (exclusive, grequired):
				raise ConfigError(
					f"{cls.__name__}: group {gname!r} has inconsistent exclusive/group_required "
					f"flags across its members; declare them the same on every field."
				)
			target = groups[gname]
		target.add_argument(*flags, **kw)

	if sub is not None:
		_build_subparsers(parser, sub, path)


def _build_subparsers(parser: argparse.ArgumentParser, sub: _Spec, path: tuple[str, ...]) -> None:
	"""Add the subparsers group for subcommand slot ``sub`` and recurse into each member.

	The visible ``dest`` is the clean field name (so argparse's own error messages
	read naturally), while reconstruction uses a path-namespaced selection default
	injected on each child — that is what keeps nested same-named slots independent.

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class Add: ...
	>>> @dataclass
	... class Root:
	...     command: Add | None
	>>> p = argparse.ArgumentParser()
	>>> _build(p, Root, ())
	>>> getattr(p.parse_args(["add"]), _sel_dest((), "command"))
	'add'
	"""
	args = get_args(sub.type)
	members = [m for m in args if m is not type(None)]
	required = type(None) not in args
	if required and sub.has_default:
		raise ConfigError(
			f"{sub.name!r}: a required subcommand union (no None member) can't take a default; "
			f"add `| None` to make the slot optional."
		)
	subparsers = parser.add_subparsers(dest=sub.name, required=required)
	sel = _sel_dest(path, sub.name)
	seen: dict[str, type] = {}
	for member in members:
		cfg = _command_config(member)
		for label in (cfg.name, *cfg.aliases):
			if label in seen:
				raise ConfigError(
					f"subcommand name/alias {label!r} is used by both {seen[label].__name__} "
					f"and {member.__name__} in {sub.type!r}."
				)
			seen[label] = member
		pkw = dict(cfg.parser_kwargs)
		if (doc := getattr(member, "__doc__", None)) and "description" not in pkw:
			pkw["description"] = inspect.cleandoc(doc)
		child = subparsers.add_parser(cfg.name, aliases=list(cfg.aliases), help=cfg.help, **pkw)
		child.set_defaults(**{sel: cfg.name})
		_build(child, member, (*path, cfg.name))


def _coerce(base: Any, value: Any) -> Any:
	"""Adapt a parsed value to its declared type: ``Optional`` unwrap, list -> tuple.

	>>> _coerce(int, 5)
	5
	>>> _coerce(tuple[int, ...], [1, 2, 3])
	(1, 2, 3)
	>>> _coerce(int | None, 5)
	5
	"""
	if (args := _union_args(base)) is not None:
		non_none = [a for a in args if a is not type(None)]
		if len(non_none) == 1:
			base = non_none[0]
	if get_origin(base) is tuple and isinstance(value, list):
		return tuple(cast(Any, value))
	return value


def _leaf_value(spec: _Spec, ns: argparse.Namespace, path: tuple[str, ...]) -> Any:
	"""Read one leaf field's value from a parsed namespace, applying its declared type.

	>>> ns = argparse.Namespace()
	>>> setattr(ns, _leaf_dest((), "n"), 5)
	>>> _leaf_value(_Spec("n", int, None, False, None), ns, ())
	5
	>>> _leaf_value(_Spec("missing", int, None, True, 9), argparse.Namespace(), ())
	9
	"""
	sentinel = object()
	value = getattr(ns, _leaf_dest(path, spec.name), sentinel)
	coerced = _coerce(spec.type, spec.default if value is sentinel else value)
	return list(cast(Any, coerced)) if isinstance(coerced, list) else coerced


def _subcommand_value(spec: _Spec, ns: argparse.Namespace, path: tuple[str, ...]) -> Any:
	"""Reconstruct the chosen subcommand instance (or the slot's default when none chosen).

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class Add: ...
	>>> @dataclass
	... class Root:
	...     command: Add | None
	>>> p = build_parser(Root)
	>>> spec = _field_specs(Root)[0]
	>>> _subcommand_value(spec, p.parse_args(["add"]), ())
	Add()
	>>> _subcommand_value(spec, p.parse_args([]), ()) is None
	True
	"""
	if not (chosen := getattr(ns, _sel_dest(path, spec.name), None)):
		return spec.default if spec.has_default else None
	member = _member_by_name(spec.type, chosen)
	return _construct(member, ns, (*path, _command_config(member).name))


def _construct(cls: type, ns: argparse.Namespace, path: tuple[str, ...]) -> Any:
	"""Rebuild a typed ``cls`` instance from a flat parsed namespace.

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class C:
	...     n: int = arg("-n")
	>>> _construct(C, build_parser(C).parse_args(["-n", "5"]), ())
	C(n=5)
	"""
	specs = _field_specs(cls)
	values = {
		spec.name: (
			_subcommand_value(spec, ns, path)
			if _is_subcommand_union(spec.type)
			else _leaf_value(spec, ns, path)
		)
		for spec in specs
	}
	return cls(**values)


@overload
def build_parser(spec: type[_T], *, parser_class: type[_P], **parser_kwargs: Any) -> _P: ...
@overload
def build_parser(spec: type[_T], **parser_kwargs: Any) -> argparse.ArgumentParser: ...
def build_parser(
	spec: type[_T],
	*,
	parser_class: type[argparse.ArgumentParser] = argparse.ArgumentParser,
	**parser_kwargs: Any,
) -> argparse.ArgumentParser:
	"""Build (but do not run) the :class:`~argparse.ArgumentParser` for ``spec``.

	Use this for raw argparse control (``parse_known_args``,
	``parse_intermixed_args``, ...), then feed the namespace to :func:`from_namespace`.

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class C:
	...     "do a thing"
	...     n: int = arg("-n", default=0)
	>>> parser = build_parser(C)
	>>> parser.description
	'do a thing'
	>>> known, extra = parser.parse_known_args(["-n", "2", "--other"])
	>>> from_namespace(C, known), extra
	(C(n=2), ['--other'])

	Pass ``parser_class`` to build into an :class:`~argparse.ArgumentParser`
	subclass; the result is typed as that subclass. Its ``__init__`` must accept
	argparse's standard keywords, since ``spec``'s docstring is forwarded as
	``description`` (as it is for a plain parser). To populate a parser you have
	already constructed yourself, use :func:`add_arguments` instead.

	>>> class Loud(argparse.ArgumentParser):
	...     pass
	>>> isinstance(build_parser(C, parser_class=Loud), Loud)
	True
	"""
	if (doc := getattr(spec, "__doc__", None)) and "description" not in parser_kwargs:
		parser_kwargs["description"] = inspect.cleandoc(doc)
	parser = parser_class(**parser_kwargs)
	_build(parser, spec, ())
	return parser


def add_arguments(parser: argparse.ArgumentParser, spec: type[Any]) -> None:
	"""Add ``spec``'s arguments to an already-constructed ``parser``.

	Unlike :func:`build_parser`, this sets no description from the spec's
	docstring and leaves the parser otherwise untouched, so a custom or parent
	parser keeps everything it already carries.

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class C:
	...     n: int = arg("-n", default=0)
	>>> parser = argparse.ArgumentParser()
	>>> add_arguments(parser, C)
	>>> from_namespace(C, parser.parse_args(["-n", "3"]))
	C(n=3)
	"""
	_build(parser, spec, ())


def from_namespace(spec: type[_T], namespace: argparse.Namespace) -> _T:
	"""Reconstruct the typed tree from a flat argparse :class:`~argparse.Namespace`.

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class C:
	...     n: int = arg("-n")
	>>> from_namespace(C, build_parser(C).parse_args(["-n", "5"]))
	C(n=5)
	"""
	return cast(_T, _construct(spec, namespace, ()))


def parse(
	spec: type[_T],
	argv: Sequence[str] | None = None,
	*,
	parser_class: type[argparse.ArgumentParser] = argparse.ArgumentParser,
	**parser_kwargs: Any,
) -> _T:
	"""Build the parser, parse ``argv`` (defaults to ``sys.argv``), return a typed ``spec``.

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class C:
	...     n: int = arg("-n", default=0)
	>>> parse(C, ["-n", "7"])
	C(n=7)
	"""
	return from_namespace(
		spec, build_parser(spec, parser_class=parser_class, **parser_kwargs).parse_args(argv)
	)
