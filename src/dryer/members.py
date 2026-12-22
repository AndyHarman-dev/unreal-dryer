"""Reflected member blocks (opt-in, `--members`): UCLASS/USTRUCT field lists compared as bundles.

Copy-paste grows fastest in config: two structs whose `UPROPERTY` fields say
the same thing with different names. This module turns each reflected class
body into one candidate, so the report names classes and structs that carry
the same bundle and could become one shared `USTRUCT`.

A block is the `field_declaration_list` of a top-level `class_specifier` or
`struct_specifier` whose `UCLASS`/`USTRUCT`/`UINTERFACE` line was erased
directly above it (crapper records those spans; the bytes in between are
whitespace). Unreal's reflected types are top-level, so classes nested in
another class are not looked at.

A field is a member when an erased `UPROPERTY(...)` span sits inside the same
body, above it, with only whitespace between. The specifier text is compared
as written, with values reduced to markers: `EditAnywhere` matches only
`EditAnywhere`, `meta=(ClampMin=...)` only `meta=(ClampMin=...)`, and
`Category="A"` matches `Category="B"`. The field's type and initializer are
compared by shape with every name dropped, so `float Speed = 0.f` and
`int32 Count = 5` are the same member shape. A block with fewer than two
members is not a candidate: one shared field is a coincidence.
"""

from __future__ import annotations

from dataclasses import dataclass

from dryer.shape import K, node_count

_REFLECTED = frozenset({"UCLASS", "USTRUCT", "UINTERFACE"})
_SPECIFIERS = ("UCLASS", "USTRUCT", "UINTERFACE", "UPROPERTY")
_MIN_MEMBERS = 2
_IDENTIFIERS = frozenset(
    {"identifier", "type_identifier", "field_identifier", "namespace_identifier"}
)
_LITERALS = frozenset(
    {
        "number_literal",
        "string_literal",
        "char_literal",
        "concatenated_string",
        "true",
        "false",
        "null",
        "nullptr",
        "boolean_literal",
    }
)
_SKIP = frozenset({"comment", "line_comment", "block_comment"})


@dataclass(frozen=True)
class MemberBlock:
    """One reflected class or struct: where it is and its normalized members."""

    file: str
    name: str
    start_line: int
    end_line: int
    members: list  # one normalized member tree per reflected field, in order


def _only_whitespace(data: bytes, start: int, end: int) -> bool:
    return not data[start:end].strip()


def _split_top_level(raw: str) -> list[str]:
    """Comma-separated parts, ignoring commas inside parentheses."""

    parts: list[str] = []
    current: list[str] = []
    depth = 0
    for char in raw:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return [part for part in (part.strip() for part in parts) if part]


def _specifier(raw: str) -> list:
    """`EditAnywhere` -> [:spec name]; `Category="X"` -> [:spec name :arg]; `meta=(...)` recurses."""

    name, equals, value = raw.partition("=")
    name = name.strip()
    if not equals:
        return [K("spec"), name]
    inner = value.strip()
    if inner.startswith("(") and inner.endswith(")"):
        nested = [_specifier(part) for part in _split_top_level(inner[1:-1])]
        return [K("spec"), name, *nested]
    return [K("spec"), name, K("arg")]


def _inner_arguments(parsed, span) -> str:
    """The text inside `NAME(...)` of one erased macro span, from the original file.

    The span's bytes are blank in the preprocessed text, so the arguments are
    read from the original source, whose bytes line up with it.
    """

    raw = parsed.source.encode("utf-8")[span.start_byte : span.end_byte].decode("utf-8", "replace")
    open_at = raw.find("(")
    if open_at < 0 or not raw.rstrip().endswith(")"):
        return raw.strip()
    return raw[open_at + 1 : raw.rfind(")")].strip()


def _shape(node, data: bytes):
    """A field's type, declarators and initializer with every name and literal dropped."""

    if node is None or not node.is_named or node.type in _SKIP:
        return None
    if node.type in _IDENTIFIERS:
        return K("symbol")
    if node.type in _LITERALS:
        return K("literal")
    children = [shape for shape in (_shape(child, data) for child in node.children) if shape]
    return [K(node.type), *children]


def _marker_for(parsed, node, names: frozenset[str]):
    """The erased macro span of one of `names` written directly above `node`, or None."""

    data = parsed.data
    found = None
    for rewrite in parsed.rewrites:
        if rewrite.name not in names:
            continue
        if rewrite.end_byte > node.start_byte:
            continue
        if not _only_whitespace(data, rewrite.end_byte, node.start_byte):
            continue
        if found is None or rewrite.start_byte > found.start_byte:
            found = rewrite
    return found


def _member(parsed, field, body) -> list | None:
    """One normalized member: its specifiers (sorted by name) and its shape, or None."""

    data = parsed.data
    span = None
    for rewrite in parsed.rewrites:
        if rewrite.name != "UPROPERTY":
            continue
        if not body.start_byte < rewrite.start_byte < field.start_byte:
            continue
        if not _only_whitespace(data, rewrite.end_byte, field.start_byte):
            continue
        if span is None or rewrite.start_byte > span.start_byte:
            span = rewrite
    if span is None:
        return None
    specifiers = [_specifier(part) for part in _split_top_level(_inner_arguments(parsed, span))]
    specifiers.sort(key=lambda entry: entry[1])
    shape = _shape(field, data)
    return [K("member"), *specifiers, shape] if shape is not None else None


def member_blocks(parsed, file: str) -> list[MemberBlock]:
    """The reflected member blocks of one parsed file, in source order."""

    data = parsed.data
    blocks: list[MemberBlock] = []
    for node in parsed.tree.root_node.children:
        if node.type not in ("class_specifier", "struct_specifier"):
            continue
        body = node.child_by_field_name("body")
        name = node.child_by_field_name("name")
        if body is None or body.type != "field_declaration_list":
            continue
        if _marker_for(parsed, node, _REFLECTED) is None:
            continue
        members = [
            member
            for member in (_member(parsed, field, body) for field in body.children)
            if member is not None
        ]
        if len(members) < _MIN_MEMBERS:
            continue
        blocks.append(
            MemberBlock(
                file=file,
                name=data[name.start_byte : name.end_byte].decode("utf-8", "replace")
                if name is not None
                else "<anonymous>",
                start_line=node.start_point[0] + 1,
                end_line=node.end_point[0] + 1,
                members=members,
            )
        )
    return blocks


def entry_parts(block: MemberBlock) -> tuple[int, frozenset[str]]:
    """(normalized node count, fingerprint set) for one block: one fingerprint per member."""

    fingerprints = frozenset(_printed(member) for member in block.members)
    return sum(node_count(member) for member in block.members), fingerprints


def _printed(member: list) -> str:
    from dryer.shape import pr

    return pr(member)
