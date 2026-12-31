"""Create small faults in a repository's Python functions, one per function.

Usage: uv run --project backend python evaluation/faults/make.py REPO SOURCE_FOLDER COUNT OUT

OUT gets `faults.json` and the changed files. It also gets `index.json`, the graph of the
original commit, so that scoring doesn't have to index again. The choice of functions and
faults is fixed: the same commit always gives the same faults.
"""

import ast
import hashlib
import json
import sys
from pathlib import Path

from changeripple.analysis import index_commit
from changeripple.core.model import Node, NodeKind
from changeripple.vcs.git import GitRepo

FLIP = {
    ast.Eq: "!=", ast.NotEq: "==", ast.Lt: ">=", ast.GtE: "<", ast.Gt: "<=", ast.LtE: ">",
    ast.Is: "is not", ast.IsNot: "is", ast.In: "not in", ast.NotIn: "in",
}  # fmt: skip

Edit = tuple[ast.AST, str, str]


def negate(function: ast.AST, source: str) -> Edit | None:
    for node in ast.walk(function):
        if isinstance(node, (ast.If, ast.IfExp, ast.While)):
            condition = ast.get_source_segment(source, node.test)
            return node.test, f"(not ({condition}))", "negated a condition"
    return None


def flip(function: ast.AST, source: str) -> Edit | None:
    for node in ast.walk(function):
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            left = ast.get_source_segment(source, node.left)
            right = ast.get_source_segment(source, node.comparators[0])
            return node, f"({left} {FLIP[type(node.ops[0])]} {right})", "flipped a comparison"
    return None


def is_none(node: ast.expr | None) -> bool:
    return node is None or (isinstance(node, ast.Constant) and node.value is None)


def lose_result(function: ast.AST, _: str) -> Edit | None:
    for node in ast.walk(function):
        if isinstance(node, ast.Return) and not is_none(node.value):
            return node.value, "None", "returned None"  # type: ignore[return-value]
    return None


def skip_call(function: ast.AST, _: str) -> Edit | None:
    for node in ast.walk(function):
        if isinstance(node, ast.Expr) and isinstance(node.value, (ast.Call, ast.Await)):
            return node, "None", "removed a call"
    return None


def drop_assignment(function: ast.AST, _: str) -> Edit | None:
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and not isinstance(node.value, ast.Constant):
            return node.value, "None", "assigned None"
    return None


OPERATORS = (negate, lose_result, flip, skip_call, drop_assignment)


def order(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def apply(source: str, edit: Edit) -> str:
    node, text, _ = edit
    lines = source.encode().splitlines(keepends=True)
    start = sum(map(len, lines[: node.lineno - 1])) + node.col_offset  # type: ignore[attr-defined]
    end = sum(map(len, lines[: node.end_lineno - 1])) + node.end_col_offset  # type: ignore[attr-defined]
    data = source.encode()
    return (data[:start] + text.encode() + data[end:]).decode()


def find(tree: ast.AST, node: Node) -> ast.AST | None:
    for item in ast.walk(tree):
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            first = min([item.lineno, *(d.lineno for d in item.decorator_list)])
            if first == node.start and item.end_lineno == node.end:
                return item
    return None


def main() -> None:
    repo, folder, count, out = (
        GitRepo(Path(sys.argv[1])),
        sys.argv[2],
        int(sys.argv[3]),
        Path(sys.argv[4]),
    )
    out.mkdir(parents=True, exist_ok=True)
    snapshot = index_commit(repo, "HEAD")
    (out / "index.json").write_text(snapshot.document.model_dump_json(by_alias=True), "utf-8")
    sources = {
        e.path: next(repo.blobs([e.blob])).decode()
        for e in repo.tree(snapshot.commit)
        if e.path.startswith(f"{folder}/") and e.path.endswith(".py") and "/alembic/" not in e.path
    }
    functions = [
        n
        for n in snapshot.document.nodes
        if n.file in sources and n.kind in (NodeKind.FUNCTION, NodeKind.METHOD)
    ]
    faults: list[dict[str, object]] = []
    for node in sorted(functions, key=lambda n: order(n.id)):
        if len(faults) == count:
            break
        source = sources[node.file]
        function = find(ast.parse(source), node)
        if function is None:
            continue
        number = len(faults)
        for step in range(len(OPERATORS)):
            edit = OPERATORS[(number + step) % len(OPERATORS)](function, source)
            if edit is None:
                continue
            changed = apply(source, edit)
            try:
                compile(changed, node.file, "exec")
            except SyntaxError:
                continue
            name = f"f{number:03}"
            (out / f"{name}.py").write_bytes(changed.encode())
            faults.append(
                {
                    "name": name, "symbol": node.id, "file": node.file, "what": edit[2],
                    "line": edit[0].lineno,  # type: ignore[attr-defined]
                    # Settings are tuned on one half, and results reported on the other.
                    "split": "tune" if number % 2 == 0 else "report",
                }
            )  # fmt: skip
            break
    data = {"commit": snapshot.commit, "faults": faults}
    (out / "faults.json").write_text(json.dumps(data, indent=1), "utf-8")
    print(f"{len(faults)} faults from {len(functions)} functions")


if __name__ == "__main__":
    main()
