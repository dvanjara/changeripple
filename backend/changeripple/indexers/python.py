"""Index Python code: symbols, calls, FastAPI routes, database tables and pytest tests."""

import re
import sys
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path, PurePosixPath

from tree_sitter import Node as Syntax

from changeripple.core.model import (
    CONFIDENCE,
    Edge,
    EdgeKind,
    Link,
    Node,
    NodeKind,
    RawIndex,
    Stats,
    Unresolved,
    node_id,
)
from changeripple.indexers.python_syntax import (
    CLASS,
    FUNCTION,
    arguments,
    decorators,
    definition,
    dotted,
    hash_tokens,
    line,
    literal,
    parse,
    text,
    walk,
)
from changeripple.indexers.python_types import Query, resolve

VERBS = {"get", "post", "put", "patch", "delete", "head", "options"}
_TEST_FILE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test)\.py$")
_SETUP_METHODS = {"setUp", "setUpClass", "tearDown", "setup_method", "setup_class", "asyncSetUp"}
_READS = {"select", "select_from", "query", "get", "get_one", "exists", "join", "outerjoin"}
_WRITES = {"insert", "update", "delete"}
_SESSION_WRITES = {"add", "add_all", "delete", "merge", "bulk_save_objects"}


@dataclass(frozen=True)
class Import:
    """`from module import name as alias`. The name is empty for `import module`."""

    module: str
    name: str
    node: Syntax


@dataclass
class Module:
    file: str
    tree: Syntax
    imports: dict[str, Import] = field(default_factory=dict)
    stars: list[Import] = field(default_factory=list)
    symbols: dict[str, Symbol] = field(default_factory=dict)
    used: set[int] = field(default_factory=set)


@dataclass
class Symbol:
    id: str
    name: str
    kind: NodeKind
    module: Module
    node: Syntax
    members: dict[str, Symbol] = field(default_factory=dict)
    value: Syntax | None = None
    # The setter and deleter of a property: using the attribute may call any of them.
    companions: list[Symbol] = field(default_factory=list)


@dataclass(frozen=True)
class Found:
    """What a name stands for: a symbol or a module, with the re-exporting files on the way."""

    symbol: Symbol | None = None
    module: Module | None = None
    via: tuple[str, ...] = ()
    external: bool = False


@dataclass
class _Router:
    module: Module
    prefix: str
    mounts: list[tuple[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class _Pending:
    """A call that needs type information."""

    query: Query
    owner: str
    name: str
    node: Syntax
    called: bool


UNKNOWN = Found()
EXTERNAL = Found(external=True)


def index_python(root: Path, files: Iterable[str]) -> RawIndex:
    return _Indexer(root, sorted(f for f in files if f.endswith(".py"))).run()


class _Indexer:
    def __init__(self, root: Path, files: list[str]) -> None:
        self.root = root
        self.modules = {f: Module(f, parse((root / f).read_bytes())) for f in files}
        folders = {str(PurePosixPath(f).parent) for f in files}
        self.packages = {
            str(PurePosixPath(f).parent) for f in files if f.endswith("/__init__.py")
        } | {"." for f in files if f == "__init__.py"}
        self.roots = tuple(
            sorted(
                {self._source_root(f) for f in folders} | {"."},
                key=lambda r: (r.count("/"), r),
            )
        )
        self.nodes: dict[str, Node] = {}
        self.edges: dict[tuple[str, str], Edge] = {}
        self.links: list[Link] = []
        self.unresolved: list[Unresolved] = []
        self.resolved = 0
        self.external = 0
        self.symbols: dict[str, Symbol] = {}
        self.places: dict[tuple[str, int], Symbol] = {}
        self.methods: set[str] = set()
        self.properties: set[str] = set()
        self.subtypes: defaultdict[str, set[str]] = defaultdict(set)
        self.routers: dict[str, _Router] = {}
        self.routes: dict[int, list[str]] = {}
        self.tables: dict[str, str] = {}
        self.depends_aliases: set[str] = set()
        self.fixtures: defaultdict[str, dict[str, Symbol]] = defaultdict(dict)
        self.autouse: list[tuple[str, Symbol]] = []
        self.pending: list[_Pending] = []

    def run(self) -> RawIndex:
        modules = list(self.modules.values())
        for module in modules:
            self._declare(module)
        for module in modules:
            self._find_bases(module)
        for module in modules:
            self._find_routers(module)
        for module in modules:
            self._find_mounts(module)
        for module in modules:
            self._declare_routes(module)
        for module in modules:
            self._find_uses(module)
        self._resolve_types()
        self._connect_overrides()
        self._upgrade_dependencies()
        return RawIndex(
            nodes=tuple(sorted(self.nodes.values(), key=lambda n: n.id)),
            edges=tuple(sorted(self.edges.values(), key=lambda e: (e.source, e.target))),
            links=tuple(sorted(self.links, key=lambda x: (x.file, x.line, x.source, x.path))),
            unresolved=tuple(sorted(self.unresolved, key=lambda u: (u.file, u.line, u.reason))),
            stats=Stats(
                resolved=self.resolved, external=self.external, unresolved=len(self.unresolved)
            ),
        )

    # ---- Nodes and edges

    def _node(
        self, file: str, name: str, kind: NodeKind, at: Syntax, signature: str = "", body: str = ""
    ) -> str:
        wanted, copy = name, 1
        while (identity := node_id(file, wanted, kind)) in self.nodes:
            copy += 1
            wanted = f"{name}~{copy}"
        self.nodes[identity] = Node(
            id=identity,
            kind=kind,
            file=file,
            start=line(at),
            end=at.end_point[0] + 1,
            signature_hash=signature,
            body_hash=body,
        )
        return identity

    def _edge(
        self, source: str, target: str, kind: EdgeKind, at: Syntax, via: tuple[str, ...] = ()
    ) -> None:
        """Keep one edge per pair of nodes: the most certain one, at its first line."""
        known = self.edges.get((source, target))
        if source == target or (known and known.confidence >= CONFIDENCE[kind]):
            return
        self.edges[source, target] = Edge(
            source=source,
            target=target,
            kind=kind,
            file=self.nodes[source].file,
            line=line(at),
            confidence=CONFIDENCE[kind],
            via=via,
        )

    def _report(self, module: Module, node: Syntax, reason: str) -> None:
        self.unresolved.append(
            Unresolved(file=module.file, line=line(node), text=text(node), reason=reason)
        )

    # ---- Step 1: declare symbols

    def _declare(self, module: Module) -> None:
        self._node(module.file, "", NodeKind.FILE, module.tree)
        declared: set[int] = set()
        self._declare_block(module, module.tree, declared)
        self._node(
            module.file,
            "",
            NodeKind.MODULE,
            module.tree,
            body=hash_tokens(
                [module.tree],
                lambda n: (
                    n.id in declared or n.type in ("import_statement", "import_from_statement")
                ),
            ),
        )

    def _declare_block(self, module: Module, block: Syntax, declared: set[int]) -> None:
        for node in block.named_children:
            inner = definition(node)
            if inner.type == FUNCTION:
                self._declare_function(module, node, None)
                declared.add(node.id)
            elif inner.type == CLASS:
                self._declare_class(module, node)
                declared.add(node.id)
            elif node.type in ("import_statement", "import_from_statement"):
                self._declare_import(module, node)
            elif node.type == "expression_statement":
                if self._declare_variable(module, node):
                    declared.add(node.id)
            elif node.type == "type_alias_statement":
                name = text(node.named_children[0]).split("[")[0]
                self._add(module, name, NodeKind.VARIABLE, node, hash_tokens([node]))
                declared.add(node.id)
            elif node.type in (
                "if_statement", "try_statement", "with_statement", "elif_clause", "else_clause",
                "except_clause", "finally_clause", "block",
            ):  # fmt: skip
                self._declare_block(module, node, declared)

    def _add(
        self,
        module: Module,
        name: str,
        kind: NodeKind,
        node: Syntax,
        body: str,
        signature: str = "",
        parent: Symbol | None = None,
    ) -> Symbol:
        full = f"{parent.name}.{name}" if parent else name
        symbol = Symbol(
            self._node(module.file, full, kind, node, signature, body), full, kind, module, node
        )
        self.symbols[symbol.id] = symbol
        self.places[module.file, line(definition(node))] = symbol
        names = [dotted(d) for d in decorators(node)]
        getter = parent.members.get(name) if parent else None
        if getter and any(n[:1] == [name] and n[-1] in ("setter", "deleter") for n in names):
            getter.companions.append(symbol)
        elif parent is None and name in module.imports and _is_fallback(node):
            pass  # `except ImportError: def main()` stands in for the import above it
        else:
            # Later definitions win, as they do in Python.
            (parent.members if parent else module.symbols)[name] = symbol
        return symbol

    def _declare_function(self, module: Module, node: Syntax, parent: Symbol | None) -> None:
        inner = definition(node)
        name = text(inner.child_by_field_name("name"))
        body = inner.child_by_field_name("body")
        in_test_class = (
            parent is None or parent.name.startswith("Test") or self._is_unittest(parent)
        )
        if _TEST_FILE.search(module.file) and name.startswith("test") and in_test_class:
            kind = NodeKind.TEST
        else:
            kind = NodeKind.METHOD if parent else NodeKind.FUNCTION
        signature = hash_tokens([node], lambda n: body is not None and n.id == body.id)
        symbol = self._add(
            module, name, kind, node, hash_tokens([body] if body else []), signature, parent
        )
        names = [dotted(d.child_by_field_name("function") or d) for d in decorators(node)]
        if parent:
            self.methods.add(name)
            if any(n and n[-1] in ("property", "cached_property") for n in names):
                self.properties.add(name)
        for decorator, parts in zip(decorators(node), names, strict=True):
            if parts and parts[-1] == "fixture":
                keywords = arguments(decorator)[1] if decorator.type == "call" else {}
                public = literal(keywords.get("name")) or name
                self.fixtures[module.file][public] = symbol
                if text(keywords.get("autouse")) == "True":
                    self.autouse.append((module.file, symbol))

    @staticmethod
    def _is_unittest(symbol: Symbol) -> bool:
        bases = definition(symbol.node).child_by_field_name("superclasses")
        return any(
            dotted(b)[-1:] in (["TestCase"], ["IsolatedAsyncioTestCase"])
            for b in (bases.named_children if bases else [])
        )

    def _declare_class(self, module: Module, node: Syntax) -> None:
        inner = definition(node)
        body = inner.child_by_field_name("body")
        members = body.named_children if body else []
        functions = {m.id for m in members if definition(m).type == FUNCTION}
        symbol = self._add(
            module,
            text(inner.child_by_field_name("name")),
            NodeKind.CLASS,
            node,
            hash_tokens([node], lambda n: n.id in functions),
        )
        for member in members:
            if member.id in functions:
                self._declare_function(module, member, symbol)
        # Python itself calls `__iter__`, `__eq__` and the like, wherever the class is used.
        for special, method in symbol.members.items():
            if special.startswith("__") and special.endswith("__") and special != "__init__":
                self._edge(symbol.id, method.id, EdgeKind.MAY_CALL, definition(method.node))
        _, keywords = arguments_of_class(inner)
        if text(keywords.get("table")) == "True" or "__tablename__" in _assigned(members):
            name = literal(_assigned(members).get("__tablename__")) or symbol.name.lower()
            table = self._node(module.file, name, NodeKind.DB_TABLE, inner)
            self.tables[symbol.id] = table
            self._edge(table, symbol.id, EdgeKind.REFERENCES, inner)

    def _declare_variable(self, module: Module, node: Syntax) -> bool:
        statement = node.named_children[0] if node.named_children else None
        if statement is None or statement.type != "assignment":
            return False
        names = _targets(statement.child_by_field_name("left"))
        if not names:
            return False
        digest = hash_tokens([node])
        for name in names:
            # `x = 1` twice is one variable whose value changes.
            known = module.symbols.get(name)
            if known and known.kind == NodeKind.VARIABLE:
                continue
            symbol = self._add(module, name, NodeKind.VARIABLE, node, digest)
            symbol.value = statement.child_by_field_name("right")
        return True

    def _declare_import(self, module: Module, node: Syntax) -> None:
        source = node.child_by_field_name("module_name")
        prefix = text(source).replace(" ", "")
        if any(child.type == "wildcard_import" for child in node.children):
            module.stars.append(Import(prefix, "*", node))
        for item in node.children_by_field_name("name"):
            name = item.child_by_field_name("name") or item
            alias = item.child_by_field_name("alias")
            path = text(name)
            if source:
                module.imports[text(alias) or path] = Import(prefix, path, node)
            elif alias:
                module.imports[text(alias)] = Import(path, "", node)
            else:
                # `import a.b` binds `a`. The whole path still counts as used code.
                module.imports.setdefault(path.split(".")[0], Import(path.split(".")[0], "", node))
                if "." in path:
                    module.imports[path] = Import(path, "", node)

    # ---- Finding modules and names

    def _source_root(self, folder: str) -> str:
        current = PurePosixPath(folder)
        while str(current) in self.packages and str(current) != ".":
            current = current.parent
        return str(current)

    def _module(self, name: str, importer: Module) -> Module | None:
        """Find a module of this repository by its dotted name."""
        folder = PurePosixPath(importer.file).parent
        dots = len(name) - len(name.lstrip("."))
        parts = [p for p in name[dots:].split(".") if p]
        if dots:
            for _ in range(dots - 1):
                folder = folder.parent
            return self._at(folder.joinpath(*parts))
        if parts and parts[0] in sys.stdlib_module_names:
            return None
        for start in dict.fromkeys((self._source_root(str(folder)), *self.roots)):
            if found := self._at(PurePosixPath(start).joinpath(*parts)):
                return found
        return None

    def _at(self, path: PurePosixPath) -> Module | None:
        return self.modules.get(str(path / "__init__.py")) or self.modules.get(f"{path}.py")

    def _is_local(self, name: str, importer: Module) -> bool:
        """True when a module that can't be found should have been in this repository."""
        if name.startswith("."):
            return True
        top = name.split(".")[0]
        if top in sys.stdlib_module_names:
            return False
        starts = (self._source_root(str(PurePosixPath(importer.file).parent)), *self.roots)
        return any(str(PurePosixPath(start) / top) in self.packages for start in starts)

    def _imported(self, module: Module, item: Import, seen: frozenset[str]) -> Found:
        target = self._module(item.module, module)
        if target is None:
            # `from . import x` in a folder without __init__.py
            if item.name and (inner := self._submodule(item, module)):
                return Found(module=inner)
            return UNKNOWN if self._is_local(item.module, module) else EXTERNAL
        if not item.name:
            return Found(module=target)
        found = self._member(target, item.name, seen)
        if found is UNKNOWN and (inner := self._submodule(item, module)):
            return Found(module=inner)
        return found

    def _submodule(self, item: Import, module: Module) -> Module | None:
        separator = "" if item.module.endswith(".") else "."
        return self._module(f"{item.module}{separator}{item.name}", module)

    def _member(self, module: Module, name: str, seen: frozenset[str] = frozenset()) -> Found:
        """Look a name up in a module, following re-exports to the original definition."""
        if symbol := module.symbols.get(name):
            return Found(symbol=symbol)
        step = f"{module.file}:{name}"
        if step in seen:
            return UNKNOWN
        seen |= {step}
        if item := module.imports.get(name):
            module.used.add(item.node.id)
            found = self._imported(module, item, seen)
            return Found(found.symbol, found.module, (module.file, *found.via), found.external)
        for star in module.stars:
            target = self._module(star.module, module)
            found = self._member(target, name, seen) if target else UNKNOWN
            if found.symbol or found.module:
                module.used.add(star.node.id)
                return Found(found.symbol, found.module, (module.file, *found.via))
        return UNKNOWN

    def _name(self, module: Module, name: str) -> Found:
        """What a name means at the top level of a module."""
        found = self._member(module, name)
        # The first file is the importing module itself, which isn't a re-export.
        if found.via[:1] == (module.file,):
            return Found(found.symbol, found.module, found.via[1:], found.external)
        return found

    def _path(self, module: Module, parts: list[str], owner: Symbol | None = None) -> Found:
        """Resolve `a.b.c` as far as it can be known without type information."""
        found = self._name(module, parts[0])
        if parts[0] in ("self", "cls") and owner and "." in owner.name:
            found = Found(symbol=module.symbols.get(owner.name.split(".")[0]))
        for index, part in enumerate(parts[1:], 1):
            if found.external:
                return EXTERNAL
            if found.module:
                inner = self._member(found.module, part)
                if inner is UNKNOWN:
                    folder = PurePosixPath(found.module.file).parent
                    is_package = found.module.file.endswith("__init__.py")
                    sub = self._at(folder / part) if is_package else None
                    if sub is None:
                        return UNKNOWN
                    inner = Found(module=sub)
                    name = ".".join(parts[: index + 1])
                    if item := module.imports.get(name):
                        module.used.add(item.node.id)
                found = Found(inner.symbol, inner.module, (*found.via, *inner.via), inner.external)
            elif found.symbol and found.symbol.kind == NodeKind.CLASS:
                member = self._class_member(found.symbol, part)
                if member is None:
                    return UNKNOWN
                found = Found(symbol=member, via=found.via)
            else:
                return UNKNOWN
        return found

    def _class_member(self, symbol: Symbol, name: str) -> Symbol | None:
        queue, seen = [symbol], {symbol.id}
        while queue:
            current = queue.pop(0)
            if member := current.members.get(name):
                return member
            for base in self._bases(current):
                if base.id not in seen:
                    seen.add(base.id)
                    queue.append(base)
        return None

    def _bases(self, symbol: Symbol) -> list[Symbol]:
        found = []
        for base in arguments_of_class(definition(symbol.node))[0]:
            parts = dotted(base.child_by_field_name("value") or base)
            target = self._path(symbol.module, parts).symbol if parts else None
            if target and target.kind == NodeKind.CLASS:
                found.append(target)
        return found

    def _find_bases(self, module: Module) -> None:
        for symbol in module.symbols.values():
            if symbol.kind != NodeKind.CLASS:
                continue
            for base in self._bases(symbol):
                self._edge(symbol.id, base.id, EdgeKind.EXTENDS, definition(symbol.node))
                self.subtypes[base.id].add(symbol.id)

    # ---- Constant strings

    def _string(self, module: Module, node: Syntax | None, depth: int = 0) -> str:
        """Work out a string without running code. Unknown parts become `{}`."""
        if node is None or depth > 8:
            return "{}"
        if (value := literal(node)) is not None:
            return value
        if node.type == "string":
            result = ""
            for child in node.children:
                if child.type == "string_content":
                    result += text(child).replace("{{", "{").replace("}}", "}")
                elif child.type == "interpolation":
                    result += self._string(
                        module, child.child_by_field_name("expression"), depth + 1
                    )
            return result
        if node.type == "concatenated_string":
            return "".join(self._string(module, c, depth + 1) for c in node.named_children)
        if node.type == "parenthesized_expression":
            return self._string(module, node.named_children[0], depth + 1)
        if node.type == "binary_operator" and text(node.child_by_field_name("operator")) == "+":
            sides = (node.child_by_field_name("left"), node.child_by_field_name("right"))
            return "".join(self._string(module, side, depth + 1) for side in sides)
        parts = dotted(node)
        if len(parts) == 1 or (parts and self._path(module, parts).symbol):
            symbol = self._path(module, parts).symbol
            if symbol and symbol.value:
                return self._string(symbol.module, symbol.value, depth + 1)
        elif parts:
            # `settings.API_V1_STR`, where `settings = Settings()`
            holder = self._path(module, parts[:-1]).symbol
            if holder and holder.value and holder.value.type == "call":
                names = dotted(holder.value.child_by_field_name("function"))
                holder = self._path(holder.module, names).symbol if names else None
            if holder and holder.kind == NodeKind.CLASS:
                body = definition(holder.node).child_by_field_name("body")
                default = _assigned(body.named_children if body else []).get(parts[-1])
                if default:
                    return self._string(holder.module, default, depth + 1)
        return "{}"

    # ---- Step 2: FastAPI routes

    def _find_routers(self, module: Module) -> None:
        for symbol in module.symbols.values():
            if symbol.value is None or symbol.value.type != "call":
                continue
            names = dotted(symbol.value.child_by_field_name("function"))
            if not names or names[-1] not in ("FastAPI", "APIRouter"):
                continue
            origin = module.imports.get(names[0])
            if origin and origin.module.split(".")[0] == "fastapi":
                prefix = arguments(symbol.value)[1].get("prefix")
                self.routers[symbol.id] = _Router(
                    module, self._string(module, prefix) if prefix else ""
                )

    def _router(self, module: Module, node: Syntax | None) -> str | None:
        parts = dotted(node)
        symbol = self._path(module, parts).symbol if parts else None
        return symbol.id if symbol and symbol.id in self.routers else None

    def _find_mounts(self, module: Module) -> None:
        for node in walk(module.tree):
            if node.type != "call":
                continue
            function = node.child_by_field_name("function")
            if function is None or text(function.child_by_field_name("attribute")) != (
                "include_router"
            ):
                continue
            positional, keywords = arguments(node)
            parent = self._router(module, function.child_by_field_name("object"))
            child = self._router(module, keywords.get("router") or next(iter(positional), None))
            if child and parent:
                prefix = keywords.get("prefix")
                self.routers[child].mounts.append(
                    (parent, self._string(module, prefix) if prefix else "")
                )

    def _prefixes(self, router: str, seen: tuple[str, ...] = ()) -> list[str]:
        own = self.routers[router]
        if not own.mounts or router in seen:
            return [own.prefix]
        return [
            before + prefix + own.prefix
            for parent, prefix in own.mounts
            for before in self._prefixes(parent, (*seen, router))
        ]

    def _declare_routes(self, module: Module) -> None:
        for symbol in module.symbols.values():
            for decorator in decorators(symbol.node):
                if decorator.type == "call":
                    self._declare_route(module, decorator, symbol)
        for node in walk(module.tree):
            function = node.child_by_field_name("function") if node.type == "call" else None
            if function and text(function.child_by_field_name("attribute")) == "add_api_route":
                positional, keywords = arguments(node)
                endpoint = keywords.get("endpoint") or next(iter(positional[1:2]), None)
                handler = self._path(module, dotted(endpoint)).symbol if dotted(endpoint) else None
                if handler:
                    self._declare_route(module, node, handler)

    def _declare_route(self, module: Module, call: Syntax, handler: Symbol) -> None:
        function = call.child_by_field_name("function")
        router = self._router(module, function.child_by_field_name("object") if function else None)
        verb = text(function.child_by_field_name("attribute")) if function else ""
        if router is None:
            return
        positional, keywords = arguments(call)
        if verb in VERBS:
            methods = [verb.upper()]
        elif verb in ("api_route", "add_api_route"):
            listed = keywords.get("methods")
            methods = [m for n in (listed.named_children if listed else []) if (m := literal(n))]
            methods = [m.upper() for m in methods] or ["GET"]
        elif verb == "websocket":
            methods = ["WEBSOCKET"]
        else:
            return
        path = self._string(module, keywords.get("path") or next(iter(positional), None))
        digest = hash_tokens([call])
        for prefix in dict.fromkeys(self._prefixes(router)):
            full = re.sub(r"\{(\w+):\w+\}", r"{\1}", prefix + path)
            for method in methods:
                route = self._node(
                    module.file, f"{method} {full or '/'}", NodeKind.ROUTE, call, digest, digest
                )
                self.routes.setdefault(call.id, []).append(route)
                self._edge(route, handler.id, EdgeKind.HANDLES, definition(handler.node))
                self._edge(route, router, EdgeKind.REFERENCES, call)

    # ---- Step 3: what each piece of code uses

    def _find_uses(self, module: Module) -> None:
        owners = {
            s.node.id: s for top in module.symbols.values() for s in (top, *top.members.values())
        }
        # Definitions that a later one replaced still have a node of their own.
        owners |= {s.node.id: s for s in self.symbols.values() if s.module is module}
        module_id = node_id(module.file, "", NodeKind.MODULE)
        self._visit(module, module.tree, [module_id], None, frozenset(), owners)
        for symbol in owners.values():
            if definition(symbol.node).type == FUNCTION:
                self._connect_fixtures(module, symbol)
        self._connect_imports(module, module_id)

    def _visit(
        self,
        module: Module,
        node: Syntax,
        ids: list[str],
        owner: Symbol | None,
        local: frozenset[str],
        owners: dict[int, Symbol],
    ) -> None:
        if symbol := owners.get(node.id):
            owner, ids = symbol, [symbol.id]
        if route := self.routes.get(node.id):
            ids = route
        if node.type in (FUNCTION, "lambda"):
            local |= _local_names(node)
        elif node.type in (
            "list_comprehension", "set_comprehension", "dictionary_comprehension",
            "generator_expression",
        ):  # fmt: skip
            local |= _comprehension_names(node)
        if node.type in ("import_statement", "import_from_statement"):
            if owner is not None:
                self._declare_local_import(module, node, ids)
            return
        if node.type == "call":
            self._visit_call(module, node, ids, owner)
        if node.type in ("identifier", "attribute") and not _is_label(node):
            self._visit_name(module, node, ids, owner, local)
            if node.type == "attribute" and dotted(node):
                return
        for child in node.children:
            self._visit(module, child, ids, owner, local, owners)

    def _declare_local_import(self, module: Module, node: Syntax, ids: list[str]) -> None:
        """An import inside a function. Its names are looked up as if imported at the top."""
        before = dict(module.imports)
        self._declare_import(module, node)
        for name, item in before.items():
            module.imports[name] = item

    def _visit_name(
        self,
        module: Module,
        node: Syntax,
        ids: list[str],
        owner: Symbol | None,
        local: frozenset[str],
    ) -> None:
        parent = node.parent
        called = (
            parent is not None
            and parent.type == "call"
            and parent.child_by_field_name("function") == node
        ) or (parent is not None and parent.type == "decorator")
        parts = dotted(node)
        found = UNKNOWN
        if parts and (parts[0] not in local or parts[0] in ("self", "cls")):
            found = self._path(module, parts, owner)
            if parts[0] in ("self", "cls") and found.symbol is None and len(parts) > 1:
                self._ask(module, node, ids, called)
                return
            if found is UNKNOWN and len(parts) > 1:
                # The last part needs type information, but the first may be a known symbol.
                base = self._name(module, parts[0])
                for size in range(len(parts) - 1, 0, -1):
                    prefix = self._path(module, parts[:size], owner)
                    if prefix.symbol:
                        self._connect(ids, prefix, EdgeKind.REFERENCES, node)
                        break
                if base.external:
                    found = EXTERNAL
        if found.symbol:
            self._connect(ids, found, EdgeKind.CALLS if called else EdgeKind.REFERENCES, node)
            if called:
                self.resolved += 1
                if found.symbol.kind == NodeKind.CLASS and (
                    init := self._class_member(found.symbol, "__init__")
                ):
                    self._connect(ids, Found(symbol=init, via=found.via), EdgeKind.CALLS, node)
        elif found.module:
            return
        elif found.external or node.type == "identifier":
            self.external += called
        elif (typed := self._typed_member(module, node, owner)) is not None:
            if typed.symbol:
                self._connect(ids, typed, EdgeKind.CALLS if called else EdgeKind.REFERENCES, node)
                self.resolved += called
            else:
                self.external += called
        else:
            self._ask(module, node, ids, called)

    def _typed_member(self, module: Module, node: Syntax, owner: Symbol | None) -> Found | None:
        """Resolve `client.get` where the code shows the type of `client`. None if it doesn't."""
        target = node.child_by_field_name("object")
        name = text(node.child_by_field_name("attribute"))
        if owner is None or target is None or name not in self.methods:
            return None
        kind = self._class_of(module, target, owner)
        if kind is None:
            return None
        if member := self._class_member(kind, name):
            return Found(symbol=member)
        # A base class from a library may define it.
        return None

    def _class_of(
        self, module: Module, node: Syntax, owner: Symbol, depth: int = 0
    ) -> Symbol | None:
        """The class of an expression, if the code states it plainly."""
        if depth > 5:
            return None
        if node.type in ("await", "parenthesized_expression"):
            return self._class_of(module, node.named_children[0], owner, depth + 1)
        if node.type == "call":
            function = node.child_by_field_name("function")
            parts = dotted(function)
            called = self._path(module, parts, owner).symbol if parts else None
            if parts and parts[0] in _local_names(definition(owner.node)):
                called = None
            if called is None and function is not None and function.type == "attribute":
                holder = function.child_by_field_name("object")
                kind = self._class_of(module, holder, owner, depth + 1) if holder else None
                name = text(function.child_by_field_name("attribute"))
                called = self._class_member(kind, name) if kind else None
            if called is None or called.kind == NodeKind.CLASS:
                return called
            result = definition(called.node).child_by_field_name("return_type")
            return self._annotated(called.module, result)
        parts = dotted(node)
        if len(parts) == 2 and parts[0] == "self" and "." in owner.name:
            return self._attribute_class(owner, parts[1], depth)
        if node.type != "identifier" or definition(owner.node).type != FUNCTION:
            return None
        function = definition(owner.node)
        name = text(node)
        for parameter, item in _parameter_nodes(function):
            if parameter == name:
                if name in _assigned_names(function):
                    return None
                return self._annotated(module, item.child_by_field_name("type"))
        found: Symbol | None = None
        for value in _values_of(function, name):
            kind = self._class_of(module, value, owner, depth + 1) if value else None
            # Two different types, or one unknown: leave it to Jedi.
            if kind is None or (found and found is not kind):
                return None
            found = kind
        return found

    def _attribute_class(self, owner: Symbol, name: str, depth: int) -> Symbol | None:
        """The class of `self.name`, from what the methods of the class assign to it."""
        parent = owner.module.symbols.get(owner.name.split(".")[0])
        found: Symbol | None = None
        for method in parent.members.values() if parent else ():
            for node in walk(definition(method.node)):
                if node.type != "assignment" or dotted(node.child_by_field_name("left")) != [
                    "self",
                    name,
                ]:
                    continue
                annotation = node.child_by_field_name("type")
                value = node.child_by_field_name("right")
                if annotation:
                    kind = self._annotated(owner.module, annotation)
                else:
                    kind = self._class_of(owner.module, value, method, depth + 1) if value else None
                if kind is None or (found and found is not kind):
                    return None
                found = kind
        return found

    def _annotated(self, module: Module, node: Syntax | None) -> Symbol | None:
        if node is None or not node.named_children:
            return None
        inner = node.named_children[0]
        parts = (literal(inner) or "").split(".") if inner.type == "string" else dotted(inner)
        symbol = self._path(module, parts).symbol if parts and parts[0] else None
        return symbol if symbol and symbol.kind == NodeKind.CLASS else None

    def _connect(self, ids: list[str], found: Found, kind: EdgeKind, node: Syntax) -> None:
        if found.symbol:
            for source in ids:
                for symbol in (found.symbol, *found.symbol.companions):
                    self._edge(source, symbol.id, kind, node, found.via)

    def _ask(self, module: Module, node: Syntax, ids: list[str], called: bool) -> None:
        """Queue an attribute for type resolution, if this repository defines such a member."""
        name = node.child_by_field_name("attribute")
        label = text(name)
        if name is None or label not in (self.methods if called else self.properties):
            self.external += called
            return
        target = node.child_by_field_name("object")
        if target is not None and target.type in ("string", "concatenated_string"):
            self.external += called  # such as "".join
            return
        row, column = name.start_point
        before = (module.tree.text or b"").split(b"\n")[row][:column].decode("utf-8", "replace")
        query = Query(module.file, row + 1, len(before))
        self.pending.extend(_Pending(query, source, label, node, called) for source in ids)

    def _visit_call(
        self, module: Module, call: Syntax, ids: list[str], owner: Symbol | None
    ) -> None:
        function = call.child_by_field_name("function")
        if function is None:
            return
        parts = dotted(function)
        name = parts[-1] if parts else text(function.child_by_field_name("attribute"))
        positional, keywords = arguments(call)
        first = positional[0] if positional else None

        if function.type == "subscript":
            self._report(module, call, "dynamic")
        elif parts == ["getattr"] and len(positional) > 1 and literal(positional[1]) is None:
            self._report(module, call, "dynamic attribute")
        elif name == "import_module" and first:
            wanted = literal(first)
            found = self._module(wanted, module) if wanted else None
            if found:
                for source in ids:
                    target_id = node_id(found.file, "", NodeKind.MODULE)
                    self._edge(source, target_id, EdgeKind.IMPORTS, call)
            elif wanted is None:
                self._report(module, call, "dynamic import")
        elif name in ("Depends", "Security") and first:
            found_name = self._path(module, dotted(first)) if dotted(first) else UNKNOWN
            self._connect(ids, found_name, EdgeKind.CALLS, call)
            if owner and owner.kind == NodeKind.VARIABLE:
                self.depends_aliases.add(owner.id)

        if function.type == "attribute" and call.id not in self.routes:
            target = function.child_by_field_name("object")
            if (name in VERBS or name == "request") and self._router(module, target) is None:
                self._visit_request(module, call, ids, name, positional, keywords)
        self._visit_query(module, name, ids, call, positional, owner)

    def _visit_request(
        self,
        module: Module,
        call: Syntax,
        ids: list[str],
        verb: str,
        positional: list[Syntax],
        keywords: dict[str, Syntax],
    ) -> None:
        method = verb.upper()
        if verb == "request":
            method = self._string(module, keywords.get("method") or next(iter(positional), None))
            method = method.upper() if method.isalpha() else "ANY"
            positional = positional[1:] if "method" not in keywords else positional
        url = keywords.get("url") or (positional[0] if positional else None)
        path = known_path(self._string(module, url)) if url else None
        if path:
            self.links.extend(
                Link(
                    source=source, kind="http", method=method, path=path,
                    file=module.file, line=line(call),
                )
                for source in ids
            )  # fmt: skip

    def _visit_query(
        self,
        module: Module,
        name: str,
        ids: list[str],
        call: Syntax,
        positional: list[Syntax],
        owner: Symbol | None,
    ) -> None:
        """Database access through SQLAlchemy and SQLModel."""
        kind = EdgeKind.READS_TABLE if name in _READS else EdgeKind.WRITES_TABLE
        if name in _READS | _WRITES:
            for argument in positional:
                self._connect_table(module, dotted(argument)[:2], ids, kind, call)
        if name in _SESSION_WRITES and owner:
            for argument in positional:
                parts = dotted(argument)
                if len(parts) == 1:
                    typed = _type_of(definition(owner.node), parts[0])
                    self._connect_table(module, typed, ids, EdgeKind.WRITES_TABLE, call)

    def _connect_table(
        self, module: Module, parts: list[str], ids: list[str], kind: EdgeKind, node: Syntax
    ) -> None:
        for size in range(len(parts), 0, -1):
            symbol = self._path(module, parts[:size]).symbol
            if symbol and (table := self.tables.get(symbol.id)):
                for source in ids:
                    self._edge(source, table, kind, node)
                return

    def _connect_imports(self, module: Module, module_id: str) -> None:
        """Imports without a resolved symbol become file-level edges, or are reported."""
        # `import a.b` is noted as `a` and `a.b`; only the full path matters here.
        longest = {i.node.id: "" for i in module.imports.values()}
        for item in module.imports.values():
            longest[item.node.id] = max(longest[item.node.id], item.module, key=len)
        for item in [*module.imports.values(), *module.stars]:
            if not item.name and longest[item.node.id].startswith(f"{item.module}."):
                continue
            target = self._module(item.module, module)
            if target is None and item.name:
                target = self._submodule(item, module)
            if target is None:
                if self._is_local(item.module, module):
                    self._report_once(module, item.node, "module not found")
            elif self._is_missing(module, target, item):
                self._report_once(module, item.node, "name not found")
            elif item.node.id not in module.used:
                self._edge(
                    module_id,
                    node_id(target.file, "", NodeKind.MODULE),
                    EdgeKind.IMPORTS,
                    item.node,
                )

    def _is_missing(self, module: Module, target: Module, item: Import) -> bool:
        """True for a name its module doesn't have, unless it may come from elsewhere."""
        if not item.name or item.name == "*" or target.tree.has_error:
            return False
        if "__getattr__" in target.symbols or any(
            self._module(star.module, target) is None for star in target.stars
        ):
            return False
        return (
            self._member(target, item.name) is UNKNOWN
            and self._submodule(item, module) is None
            and item.name not in _names_set_anywhere(target.tree)
        )

    def _report_once(self, module: Module, node: Syntax, reason: str) -> None:
        if not any(
            u.file == module.file and u.line == line(node) and u.reason == reason
            for u in self.unresolved
        ):
            self._report(module, node, reason)

    # ---- pytest

    def _connect_fixtures(self, module: Module, symbol: Symbol) -> None:
        is_fixture = symbol in self.fixtures[module.file].values()
        if symbol.kind != NodeKind.TEST and not is_fixture:
            return
        function = definition(symbol.node)
        names = _parameters(function)
        nodes = [symbol.node]
        if "." in symbol.name and (parent := module.symbols.get(symbol.name.split(".")[0])):
            nodes.append(parent.node)
            for setup in _SETUP_METHODS:
                if symbol.kind == NodeKind.TEST and (method := self._class_member(parent, setup)):
                    self._edge(symbol.id, method.id, EdgeKind.CALLS, function)
        for decorator in (d for n in nodes for d in decorators(n) if d.type == "call"):
            if dotted(decorator.child_by_field_name("function"))[-1:] == ["usefixtures"]:
                names |= {v for a in arguments(decorator)[0] if (v := literal(a))}
        for name in sorted(names):
            if (fixture := self._fixture(module, name, symbol)) is not None:
                self._edge(symbol.id, fixture.id, EdgeKind.CALLS, function)
        if symbol.kind == NodeKind.TEST:
            for file, fixture in self.autouse:
                folder = str(PurePosixPath(file).parent)
                applies = file == module.file or (
                    file.endswith("conftest.py")
                    and (folder == "." or module.file.startswith(f"{folder}/"))
                )
                if applies:
                    self._edge(symbol.id, fixture.id, EdgeKind.CALLS, function)

    def _fixture(self, module: Module, name: str, user: Symbol) -> Symbol | None:
        """The closest fixture: same file, imported, then conftest.py files going up."""
        own = self.fixtures[module.file].get(name)
        if own and own is not user:
            return own
        imported = self._name(module, name).symbol
        if imported and imported in self.fixtures[imported.module.file].values():
            return imported
        folder = PurePosixPath(module.file).parent
        for place in (folder, *folder.parents):
            found = self.fixtures.get(str(place / "conftest.py"), {}).get(name)
            if found and found is not user:
                return found
        return None

    # ---- Step 4: links that need the whole repository

    def _resolve_types(self) -> None:
        roots = tuple(r for r in self.roots if r != ".") or (".",)
        answers = resolve(self.root, roots, list(dict.fromkeys(p.query for p in self.pending)))
        counted: set[Query] = set()
        for item in self.pending:
            places = answers.get(item.query, [])
            symbols = [s for place in places if (s := self.places.get(place))]
            first = item.query not in counted
            counted.add(item.query)
            kind = EdgeKind.CALLS if item.called else EdgeKind.REFERENCES
            for symbol in symbols:
                self._connect([item.owner], Found(symbol=symbol), kind, item.node)
            if first and item.called:
                if symbols:
                    self.resolved += 1
                elif places:
                    self.external += 1
                else:
                    self._report(self.modules[item.query.file], item.node, "unknown type")

    def _connect_overrides(self) -> None:
        """A call to a base method may reach any class that overrides it."""
        for edge in list(self.edges.values()):
            target = self.symbols.get(edge.target)
            if edge.kind != EdgeKind.CALLS or target is None or "." not in target.name:
                continue
            parent, name = target.name.rsplit(".", 1)
            if name.startswith("__") or not (base := target.module.symbols.get(parent)):
                continue
            queue, seen = [base.id], {base.id}
            while queue:
                for child in sorted(self.subtypes[queue.pop()] - seen):
                    seen.add(child)
                    queue.append(child)
                    if (method := self.symbols[child].members.get(name)) is not None:
                        known = self.edges.get((edge.source, method.id))
                        if edge.source != method.id and known is None:
                            self.edges[edge.source, method.id] = edge.model_copy(
                                update={
                                    "target": method.id,
                                    "kind": EdgeKind.MAY_CALL,
                                    "confidence": CONFIDENCE[EdgeKind.MAY_CALL],
                                }
                            )

    def _upgrade_dependencies(self) -> None:
        """FastAPI calls what `SessionDep = Annotated[Session, Depends(get_db)]` points to."""
        for key, edge in self.edges.items():
            if edge.target in self.depends_aliases and edge.kind == EdgeKind.REFERENCES:
                self.edges[key] = edge.model_copy(
                    update={"kind": EdgeKind.CALLS, "confidence": CONFIDENCE[EdgeKind.CALLS]}
                )


def known_path(url: str) -> str | None:
    """Drop the server name, query and fragment. None when no fixed part is left."""
    path = re.sub(r"(?i)^[a-z][a-z+.-]*://[^/?#]*", "", url)
    path = re.sub(r"^\{\}(?=/)", "", path)
    path = re.sub(r"[?#].*$", "", path)
    if not path and "://" in url:
        return "/"
    return path if path.startswith("/") else None


def arguments_of_class(node: Syntax) -> tuple[list[Syntax], dict[str, Syntax]]:
    positional: list[Syntax] = []
    keywords: dict[str, Syntax] = {}
    bases = node.child_by_field_name("superclasses")
    for item in bases.named_children if bases else []:
        value = item.child_by_field_name("value")
        if item.type == "keyword_argument" and value:
            keywords[text(item.child_by_field_name("name"))] = value
        else:
            positional.append(item)
    return positional, keywords


def _assigned(statements: list[Syntax]) -> dict[str, Syntax]:
    found = {}
    for statement in statements:
        node = statement.named_children[0] if statement.named_children else None
        if node is None or node.type != "assignment":
            continue
        value = node.child_by_field_name("right")
        if value:
            found[text(node.child_by_field_name("left"))] = value
    return found


def _is_fallback(node: Syntax) -> bool:
    parent = node.parent
    while parent is not None and parent.type in ("block", "decorated_definition"):
        parent = parent.parent
    return parent is not None and parent.type == "except_clause"


def _targets(node: Syntax | None) -> list[str]:
    if node is None:
        return []
    if node.type == "identifier":
        return [text(node)]
    if node.type in ("pattern_list", "tuple_pattern", "list_pattern", "list_splat_pattern"):
        return [name for child in node.named_children for name in _targets(child)]
    return []


def _parameter_nodes(function: Syntax) -> Iterator[tuple[str, Syntax]]:
    found = function.child_by_field_name("parameters")
    for item in found.named_children if found else []:
        name = item.child_by_field_name("name") or item
        while name.type in ("typed_parameter", "list_splat_pattern", "dictionary_splat_pattern"):
            name = name.named_children[0]
        if name.type == "identifier":
            yield text(name), item


def _parameters(function: Syntax) -> set[str]:
    return {name for name, _ in _parameter_nodes(function)}


@cache
def _local_names(function: Syntax) -> frozenset[str]:
    """Names a function gives its own meaning: parameters and assigned variables."""
    names = _parameters(function)
    shared: set[str] = set()
    body = function.child_by_field_name("body")
    nested = (FUNCTION, CLASS, "lambda")
    for node in walk(body, lambda n: n.type not in nested) if body else ():
        if node.type in ("assignment", "for_statement", "augmented_assignment"):
            names |= set(_targets(node.child_by_field_name("left")))
        elif node.type == "named_expression" or node.type in (FUNCTION, CLASS):
            names.add(text(node.child_by_field_name("name")))
        elif node.type == "as_pattern_target":
            names |= {name for child in node.named_children for name in _targets(child)}
        elif node.type in ("global_statement", "nonlocal_statement"):
            shared |= {text(child) for child in node.named_children}
    return frozenset(names - shared)


def _names_set_anywhere(tree: Syntax) -> set[str]:
    """Names a module sets in ways that aren't declared as symbols, such as in a loop."""
    found: set[str] = set()
    for node in walk(tree, lambda n: n.type not in (FUNCTION, CLASS)):
        if node.type in ("assignment", "for_statement"):
            found |= set(_targets(node.child_by_field_name("left")))
        elif node.type in ("as_pattern_target", "named_expression"):
            found |= {text(child) for child in node.named_children}
    return found


@cache
def _values(function: Syntax) -> dict[str, tuple[Syntax | None, ...]]:
    """What each local variable is set to. None stands for a value that isn't plain."""
    found: defaultdict[str, list[Syntax | None]] = defaultdict(list)
    for node in walk(function):
        if node.type == "assignment":
            left = node.child_by_field_name("left")
            for name in _targets(left):
                plain = left is not None and left.type == "identifier"
                found[name].append(node.child_by_field_name("right") if plain else None)
        elif node.type == "as_pattern":
            item = node.parent
            value = node.named_children[0]
            caught = item is not None and item.type == "except_clause"
            for target in node.children_by_field_name("alias"):
                for child in target.named_children:
                    for name in _targets(child):
                        is_with = item is not None and item.type == "with_item"
                        found[name].append(value if is_with and not caught else None)
        elif node.type in ("for_statement", "for_in_clause", "augmented_assignment"):
            for name in _targets(node.child_by_field_name("left")):
                found[name].append(None)
        elif node.type == "named_expression":
            found[text(node.child_by_field_name("name"))].append(None)
    return {name: tuple(values) for name, values in found.items()}


def _values_of(function: Syntax, name: str) -> tuple[Syntax | None, ...]:
    return _values(function).get(name, ())


def _assigned_names(function: Syntax) -> set[str]:
    return set(_values(function))


def _comprehension_names(node: Syntax) -> frozenset[str]:
    return frozenset(
        name
        for child in node.named_children
        if child.type == "for_in_clause"
        for name in _targets(child.child_by_field_name("left"))
    )


def _is_label(node: Syntax) -> bool:
    """True for names that declare something or label an argument, so they refer to nothing."""
    parent = node.parent
    if parent is None:
        return False
    if parent.type in ("keyword_argument", FUNCTION, CLASS, "default_parameter",
                       "typed_default_parameter"):  # fmt: skip
        return parent.child_by_field_name("name") == node
    if parent.type in ("parameters", "lambda_parameters", "typed_parameter", "global_statement"):
        return True
    if parent.type in ("assignment", "for_statement", "for_in_clause"):
        return parent.child_by_field_name("left") == node and node.type == "identifier"
    # An attribute's name is looked up together with the whole attribute.
    return parent.type == "attribute" and parent.child_by_field_name("attribute") == node


def _type_of(function: Syntax, name: str) -> list[str]:
    """The class of a local variable, from its annotation or the call that creates it."""
    for parameter, node in _parameter_nodes(function) if function.type == FUNCTION else ():
        if parameter == name:
            annotation = node.child_by_field_name("type")
            return dotted(annotation.named_children[0]) if annotation else []
    found: list[str] = []
    for node in walk(function):
        if node.type != "assignment" or text(node.child_by_field_name("left")) != name:
            continue
        annotation = node.child_by_field_name("type")
        value = node.child_by_field_name("right")
        if annotation:
            found = dotted(annotation.named_children[0])
        elif value and value.type == "call":
            called = value.child_by_field_name("function")
            first = next(iter(arguments(value)[0]), None)
            # `Item(...)`, `Item.model_validate(...)` or `session.get(Item, id)`
            is_get = dotted(called)[-1:] in (["get"], ["get_one"])
            found = dotted(first) if is_get else dotted(called)
    return found
