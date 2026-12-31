"""Small helpers over the Tree-sitter syntax tree of a Python file."""

import ast
import hashlib
from collections.abc import Callable, Iterator

import tree_sitter_python
from tree_sitter import Language, Node, Parser

LANGUAGE = Language(tree_sitter_python.language())
FUNCTION = "function_definition"
CLASS = "class_definition"


def parse(source: bytes) -> Node:
    return Parser(LANGUAGE).parse(source).root_node


def text(node: Node | None) -> str:
    return (node.text or b"").decode("utf-8", "replace") if node else ""


def line(node: Node) -> int:
    return node.start_point[0] + 1


def walk(node: Node, into: Callable[[Node], bool] = lambda _: True) -> Iterator[Node]:
    """All nodes below this one. `into` decides whether to look inside a node."""
    stack = [*reversed(node.children)]
    while stack:
        current = stack.pop()
        yield current
        if into(current):
            stack.extend(reversed(current.children))


def definition(node: Node) -> Node:
    """The function or class inside a decorated definition."""
    inner = node.child_by_field_name("definition")
    return inner if node.type == "decorated_definition" and inner else node


def decorators(node: Node) -> list[Node]:
    """The expressions after each `@`."""
    if node.type != "decorated_definition":
        return []
    return [d.named_children[0] for d in node.children if d.type == "decorator"]


def dotted(node: Node | None) -> list[str]:
    """["a", "b", "c"] for `a.b.c`, or an empty list for anything else."""
    if node is None:
        return []
    if node.type == "identifier":
        return [text(node)]
    if node.type == "attribute":
        left = dotted(node.child_by_field_name("object"))
        return [*left, text(node.child_by_field_name("attribute"))] if left else []
    return []


def arguments(call: Node) -> tuple[list[Node], dict[str, Node]]:
    """The positional and keyword arguments of a call."""
    positional: list[Node] = []
    keywords: dict[str, Node] = {}
    found = call.child_by_field_name("arguments")
    for item in found.named_children if found else []:
        value = item.child_by_field_name("value")
        if item.type == "keyword_argument" and value:
            keywords[text(item.child_by_field_name("name"))] = value
        elif item.type != "comment":
            positional.append(item)
    return positional, keywords


def literal(node: Node | None) -> str | None:
    """The value of a plain string, or None."""
    if node is None or node.type not in ("string", "concatenated_string"):
        return None
    try:
        value = ast.literal_eval(text(node))
    except SyntaxError, ValueError:
        return None
    return value if isinstance(value, str) else None


def _is_docstring(node: Node) -> bool:
    return (
        node.type == "expression_statement"
        and len(node.named_children) == 1
        and node.named_children[0].type == "string"
    )


def hash_tokens(nodes: list[Node], skip: Callable[[Node], bool] = lambda _: False) -> str:
    """Hash code by its tokens. Comments, docstrings and formatting don't change it."""
    tokens: list[str] = []

    def add(node: Node) -> None:
        if node.type == "comment" or _is_docstring(node) or skip(node):
            return
        if node.type == "string" and (value := literal(node)) is not None:
            tokens.append(repr(value))
        elif node.type == "string" or not node.children:
            token = text(node)
            if token in (")", "]", "}") and tokens and tokens[-1] == ",":
                tokens.pop()
            if token.strip():
                tokens.append(token)
        else:
            # Indentation has meaning, but only shows in the tree and not in the tokens.
            if node.type == "block":
                tokens.append("<block>")
            for child in node.children:
                add(child)
            if node.type == "block":
                tokens.append("</block>")

    for node in nodes:
        add(node)
    return hashlib.sha256("\n".join(tokens).encode()).hexdigest()[:16]
