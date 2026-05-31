from argtree import arg

# arg()'s mapping of standard keywords is exercised by its doctests; these cover
# only what the doctests do not: sentinel handling, the escape hatch, and the
# separation of argtree-only keywords from forwarded argparse kwargs.


def test_const_none_is_distinguishable_from_unset() -> None:
	assert "const" not in arg("--x").kwargs
	assert arg("--x", const=None).kwargs == {"const": None}


def test_default_is_separate_from_forwarded_kwargs() -> None:
	marker = arg("-n", default=3)
	assert marker.default == 3
	assert "default" not in marker.kwargs


def test_omitted_default_is_a_shared_unset_sentinel() -> None:
	# No public "unset" value is exposed; two omitted defaults share its identity.
	assert arg("-n").default is arg("-x").default


def test_argtree_only_keywords_stay_out_of_kwargs() -> None:
	marker = arg("p", positional=True, group="g", exclusive=True, group_required=True)
	assert (marker.positional, marker.group, marker.exclusive, marker.group_required) == (
		True,
		"g",
		True,
		True,
	)
	assert marker.kwargs == {}


def test_escape_hatch_passes_unknown_keywords_through() -> None:
	assert arg("--x", getter=42).kwargs == {"getter": 42}


def test_version_dest_help_are_forwarded() -> None:
	assert arg("--x", version="1.0", dest="xx", help="h").kwargs == {
		"version": "1.0",
		"dest": "xx",
		"help": "h",
	}
