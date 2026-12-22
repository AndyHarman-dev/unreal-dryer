"""C++ candidates: function bodies from crapper's C++ reader, with Unreal noise removed.

crapper parses the file (macro rewrite, `#if` fallback, project macros from
`.ubmode/unreal.toml`) and hands back each function definition's node. Dryer
normalizes those nodes like any other language's, plus three rules for
Unreal files:

- Noise macros carry no logic of their own. A logging, assert or profiling
  macro written as a statement is dropped, so extra log lines neither create
  nor hide a match. Written inside an expression (`if (!ensure(X))`) it
  becomes one marker for its family.
- `LOCTEXT(...)` and `NSLOCTEXT(...)` are text literals. `TEXT("x")` already
  is one after the macro rewrite.
- Boilerplate overrides that every class writes the same way
  (`GetLifetimeReplicatedProps`, `StartupModule`, ...) are not compared, nor
  is a function with a `// dryer:ignore` comment directly above it. A
  project adds names in `.ubmode/unreal.toml` under `[dryer] ignore_functions`.

Other macros stay as calls, so `DOREPLIFETIME`, `GET_MEMBER_NAME_CHECKED` and
`Cast<T>` count by name.
"""

from __future__ import annotations

import re

from dryer.crapper_link import ensure_crapper
from dryer.shape import K

_NOISE_FAMILIES = (
    ("log", re.compile(r"UE_C?V?LOG[A-Z_]*")),
    (
        "assert",
        re.compile(
            r"(?:check|verify)(?:f|Slow|fSlow|Code|NoEntry|NoReentry|NoRecursion)?"
            r"|ensure(?:Msgf|Always|AlwaysMsgf)?|unimplemented"
        ),
    ),
    (
        "profile",
        re.compile(
            r"(?:QUICK_)?SCOPE_CYCLE_COUNTER|TRACE_CPUPROFILER_EVENT_SCOPE[A-Z_]*"
            r"|SCOPED_NAMED_EVENT[A-Z_]*|CSV_SCOPED_[A-Z_]+|LLM_SCOPE[A-Z_]*|SCOPE_LOG_TIME[A-Z_]*"
        ),
    ),
)
_TEXT_MACROS = frozenset({"LOCTEXT", "NSLOCTEXT", "INVTEXT"})
_LITERALS = frozenset({"concatenated_string", "user_defined_literal"})

BOILERPLATE = frozenset(
    {
        "GetLifetimeReplicatedProps",
        "StartupModule",
        "ShutdownModule",
        "PostEditChangeProperty",
        "PostEditChangeChainProperty",
        "IsDataValid",
        "GetPrimaryAssetId",
    }
)
_IGNORE_MARK = "dryer:ignore"


def noise_family(name: str) -> str | None:
    for family, pattern in _NOISE_FAMILIES:
        if pattern.fullmatch(name):
            return family
    return None


class Dialect:
    """The astnorm hook for one C++ file. `unreal` turns the macro rules on."""

    def __init__(self, data: bytes, unreal: bool):
        self.data = data
        self.unreal = unreal

    def _name(self, node) -> str | None:
        """The plain identifier a call is made through, or None."""

        function = node.child_by_field_name("function")
        if function is None or function.type != "identifier":
            return None
        return self.data[function.start_byte : function.end_byte].decode("utf-8")

    def _noise_call(self, node) -> str | None:
        if node.type != "call_expression":
            return None
        name = self._name(node)
        return None if name is None else noise_family(name)

    def _dropped(self, node) -> bool:
        """An empty statement, or a statement that is only a noise macro."""

        if node.type != "expression_statement":
            return False
        named = node.named_children
        if not named:
            return True  # `;` left by a statement macro written without one
        return self.unreal and len(named) == 1 and self._noise_call(named[0]) is not None

    def leaf(self, node, pending):
        """The normalized value when C++ decides it, else `pending`."""

        if node.type in _LITERALS:
            return K("literal")
        if self._dropped(node):
            return None
        if not self.unreal or node.type != "call_expression":
            return pending
        if self._name(node) in _TEXT_MACROS:
            return K("literal")
        family = self._noise_call(node)
        if family is not None:
            return [K("noise"), family]
        return pending


def _outermost(node):
    """A template's definition hangs under `template_declaration`; comments sit beside that."""

    while node.parent is not None and node.parent.type == "template_declaration":
        node = node.parent
    return node


def _marked_ignore(definition) -> bool:
    """`// dryer:ignore` in the comment block that ends right above the function."""

    node = _outermost(definition.node)
    line = node.start_point[0]
    current = node.prev_sibling
    while current is not None and current.type == "comment" and current.end_point[0] >= line - 1:
        text = definition.data[current.start_byte : current.end_byte].decode("utf-8", "replace")
        if _IGNORE_MARK in text:
            return True
        line = current.start_point[0]
        current = current.prev_sibling
    return False


def _ignored_names(path: str) -> frozenset[str]:
    crapper = ensure_crapper()
    config = crapper.ubconfig.config_for(path)
    return BOILERPLATE | frozenset(crapper.ubconfig.load_dryer(config).ignore_functions)


def definitions(source: str, path: str):
    """crapper's definitions for the file minus ignored ones, and a warning or None."""

    reader = ensure_crapper().languages.cpp
    found = reader.definitions(source, path)
    ignored = _ignored_names(path)
    kept = [d for d in found if d.function.name not in ignored and not _marked_ignore(d)]
    return kept, _warning(kept)


def _warning(kept) -> str | None:
    broken = [f"{d.function.name} (line {d.error_line})" for d in kept if d.error_line is not None]
    if not broken:
        return None
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return (
        f" C++ parse error inside {', '.join(broken[:3])}{more}; duplicates there may be missed. "
        "If a project macro causes it, list the macro under [macros] in .ubmode/unreal.toml."
    )
