from changeripple.core.model import Edge, EdgeKind, IndexDocument, Link, Node, NodeKind, RawIndex
from changeripple.graph.link import join
from changeripple.graph.traverse import Graph, Limits


def node(name: str, kind: NodeKind = NodeKind.FUNCTION) -> Node:
    return Node(id=f"a.py#{name}:{kind}", kind=kind, file="a.py", start=1, end=1)


def edge(
    source: str, target: str, confidence: float = 1.0, kind: EdgeKind = EdgeKind.CALLS
) -> Edge:
    return Edge(
        source=f"a.py#{source}:function",
        target=f"a.py#{target}:function",
        kind=kind,
        file="a.py",
        line=1,
        confidence=confidence,
    )


def graph(*edges: Edge) -> Graph:
    names = {n.split("#")[1].split(":")[0] for e in edges for n in (e.source, e.target)}
    return Graph(IndexDocument(nodes=tuple(node(n) for n in sorted(names)), edges=edges))


def scores(found: Graph, start: str, limits: Limits | None = None) -> dict[str, float]:
    reached = found.impact([f"a.py#{start}:function"], limits).reached
    return {k.split("#")[1].split(":")[0]: round(v.score, 3) for k, v in reached.items()}


def test_scores_multiply_and_only_dependents_are_reached() -> None:
    found = graph(edge("b", "a"), edge("c", "b", 0.5), edge("a", "below"))

    assert scores(found, "a") == {"a": 1.0, "b": 0.8, "c": 0.32}


def test_the_best_path_wins_even_when_longer() -> None:
    found = graph(edge("d", "a", 0.3), edge("b", "a"), edge("d", "b"))
    reach = found.impact(["a.py#a:function"]).reached["a.py#d:function"]

    assert round(reach.score, 3) == 0.64
    assert [e.source for e in reach.path()] == ["a.py#b:function", "a.py#d:function"]


def test_cycles_end() -> None:
    assert scores(graph(edge("a", "b"), edge("b", "a")), "a") == {"a": 1.0, "b": 0.8}


def test_limits_stop_the_walk_and_say_so() -> None:
    chain = graph(*(edge(f"n{i + 1:02}", f"n{i:02}") for i in range(20)))
    by_hops = chain.impact(["a.py#n00:function"], Limits(min_score=0, max_hops=3))
    by_score = chain.impact(["a.py#n00:function"], Limits(min_score=0.5))

    assert (len(by_hops.reached), by_hops.cut_off) == (4, frozenset({"a.py#n04:function"}))
    assert (len(by_score.reached), by_score.cut_off) == (4, frozenset({"a.py#n04:function"}))


def test_co_changes_are_never_chained() -> None:
    co = EdgeKind.CO_CHANGES
    found = graph(edge("b", "a", 0.3, co), edge("c", "b"), edge("d", "a"), edge("e", "d", 0.3, co))

    assert set(scores(found, "a")) == {"a", "b", "d"}


def route(name: str) -> Node:
    return Node(id=f"r.py#{name}:route", kind=NodeKind.ROUTE, file="r.py", start=1, end=1)


def linked(path: str, *routes: str, method: str = "GET") -> tuple[list[tuple[str, float]], int]:
    link = Link(
        source="a.py#f:function", kind="http", method=method, path=path, file="a.py", line=1
    )
    document = join([RawIndex(nodes=tuple(map(route, routes))), RawIndex(links=(link,))])
    found = [(e.target[5:-6], e.confidence) for e in document.edges]
    return found, len(document.unresolved)


def test_requests_match_routes_by_method_and_path() -> None:
    routes = ("GET /users/me", "GET /users/{user_id}", "DELETE /users/{user_id}", "GET /api/items")

    assert linked("/users/me/", *routes) == ([("GET /users/me", 0.8)], 0)
    assert linked("/users/{}", *routes) == ([("GET /users/{user_id}", 0.8)], 0)
    assert linked("/users/7", *routes, method="DELETE") == ([("DELETE /users/{user_id}", 0.8)], 0)
    assert linked("/items", *routes) == ([("GET /api/items", 0.6)], 0)
    assert linked("/nowhere", *routes) == ([], 1)
    assert linked("/users") == ([], 0)
