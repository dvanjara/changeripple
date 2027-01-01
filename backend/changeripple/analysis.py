"""The full analysis of a change, used by the command line and the GitHub action."""

from dataclasses import dataclass
from pathlib import PurePosixPath

from changeripple.changes.detect import detect_changes
from changeripple.changes.hidden import find_hidden
from changeripple.core.blocklist import BlockList
from changeripple.core.config import RepoConfig
from changeripple.core.model import (
    CONFIDENCE,
    Analysis,
    AnalysisStatus,
    Change,
    ChangeKind,
    Edge,
    EdgeKind,
    Impacted,
    IndexDocument,
    NodeKind,
    SkippedFile,
    node_id,
)
from changeripple.graph.traverse import Graph, Limits, Reach
from changeripple.history.mine import History, mine_history
from changeripple.indexers.frameworks import detect_frameworks
from changeripple.indexers.repository import index_repository, is_code, is_ignored
from changeripple.indexers.runners import find_runners
from changeripple.risk.confidence import rate_confidence
from changeripple.risk.features import Features
from changeripple.risk.score import score_risk
from changeripple.store.graphs import GraphStore, Snapshot, graph_key
from changeripple.testselect.coverage import Coverage, tests_covering
from changeripple.testselect.rank import rank_tests
from changeripple.vcs.git import GitRepo
from changeripple.vcs.workcopy import MAX_FILE_BYTES, SkipReason, WorkCopy, load_config, work_copy

# A pull request can need two graphs. On GitHub's machines, each took up to 15 seconds for a
# megabyte of code (evaluation/results/phase-7.md), and the job has 15 minutes.
MAX_CODE_MB = 25
# The rest is only copied, so these just protect the disk.
MAX_FILES = 50_000
MAX_MB = 500


class TooLargeError(Exception):
    pass


def _too_large(repo: GitRepo, commit: str, config: RepoConfig) -> str | None:
    """Why this commit is too large to analyse, or None. Needs no file's content."""
    entries = [e for e in repo.tree(commit) if e.size <= MAX_FILE_BYTES]
    code = sum(e.size for e in entries if is_code(e.path) and not is_ignored(e.path, config))
    if code > MAX_CODE_MB * 1_000_000:
        return f"the repository has more than {MAX_CODE_MB} MB of code"
    if len(entries) > MAX_FILES:
        return f"the repository has more than {MAX_FILES:,} files"
    if sum(e.size for e in entries) > MAX_MB * 1_000_000:
        return f"the repository has more than {MAX_MB} MB of files"
    return None


def snapshot(repo: GitRepo, commit: str, config: RepoConfig, block_list: BlockList) -> Snapshot:
    with work_copy(repo, commit, block_list) as copy:
        document = index_repository(copy, config)
        tests = {n.file for n in document.nodes if n.kind == NodeKind.TEST}
        return Snapshot(
            copy.commit,
            document,
            detect_frameworks(copy.root, _considered(copy, config)),
            copy.skipped,
            find_runners(copy.root, copy.files, tests),
        )


def _considered(copy: WorkCopy, config: RepoConfig) -> list[str]:
    return [f for f in copy.files if not is_ignored(f, config)]


@dataclass(frozen=True)
class Rules:
    """The two commits to compare, and what may be read from them."""

    base: str
    head: str
    config: RepoConfig
    block_list: BlockList
    renamed: dict[str, str]
    exact: frozenset[str]


def find_rules(repo: GitRepo, base_ref: str, head_ref: str) -> Rules:
    head = repo.commit(head_ref)
    base = repo.merge_base(base_ref, head)
    # Settings come from the base branch, so a pull request can't weaken its own rules.
    config = load_config(repo, repo.commit(base_ref))
    exact, renamed = _renamed_secrets(repo, base, head, config)
    return Rules(
        base, head, config, BlockList(config.sensitive_paths, exact), renamed, frozenset(exact)
    )


def _base_key(repo: GitRepo, rules: Rules) -> str:
    present = {e.path for e in repo.tree(rules.base)}
    return graph_key(rules.base, rules.config, rules.exact & present)


def find_graph_key(repo: GitRepo, base_ref: str, head_ref: str) -> str:
    """The key under which the graph of the merge base is saved."""
    return _base_key(repo, find_rules(repo, base_ref, head_ref))


def _base_snapshot(repo: GitRepo, rules: Rules, graphs: GraphStore | None) -> Snapshot:
    key = _base_key(repo, rules) if graphs else ""
    found = graphs.load(key) if graphs else None
    if found is None:
        found = snapshot(repo, rules.base, rules.config, rules.block_list)
        if graphs:
            graphs.save(key, found)
    return found


def index_commit(repo: GitRepo, ref: str, graphs: GraphStore | None = None) -> Snapshot:
    rules = find_rules(repo, ref, ref)
    if problem := _too_large(repo, rules.base, rules.config):
        raise TooLargeError(problem)
    return _base_snapshot(repo, rules, graphs)


def analyze(
    repo: GitRepo,
    base_ref: str,
    head_ref: str,
    limits: Limits | None = None,
    coverage: Coverage | None = None,
    graphs: GraphStore | None = None,
) -> Analysis:
    rules = find_rules(repo, base_ref, head_ref)
    base, head, config, block_list = rules.base, rules.head, rules.config, rules.block_list

    old_files = {e.path: e for e in repo.tree(base)}
    new_files = {e.path: e for e in repo.tree(head)}
    changed = sorted(
        p for p in old_files.keys() | new_files.keys() if old_files.get(p) != new_files.get(p)
    )
    sensitive = tuple(p for p in changed if block_list.blocks(p))
    readable = [p for p in changed if p not in sensitive]
    hidden = find_hidden(repo, old_files, new_files, readable, rules.renamed)
    too_large = _too_large(repo, base, config) or _too_large(repo, head, config)
    if too_large or not any(is_code(p) and not is_ignored(p, config) for p in readable):
        return Analysis(
            status=AnalysisStatus.NOT_ASSESSED,
            base=base,
            head=head,
            not_assessed=tuple(
                SkippedFile(path=p, reason=too_large or _why_not(p, config, {})) for p in readable
            ),
            sensitive=sensitive,
            hidden=hidden,
        )

    before = _base_snapshot(repo, rules, graphs)
    after = snapshot(repo, head, config, block_list)
    skipped = {**before.skipped, **after.skipped}
    not_assessed = tuple(
        SkippedFile(path=p, reason=_why_not(p, config, skipped))
        for p in readable
        if not is_code(p) or is_ignored(p, config) or p in skipped
    )
    changes = detect_changes(before.document, after.document, rules.renamed)
    if len(not_assessed) + len(sensitive) == len(changed):
        status = AnalysisStatus.NOT_ASSESSED
    else:
        status = AnalysisStatus.ASSESSED if changes else AnalysisStatus.NO_IMPACT

    code = [p for p in readable if is_code(p) and not is_ignored(p, config)]
    result = assess(
        before.document,
        after.document,
        changes,
        config,
        mine_history(repo, base, code),
        limits,
        coverage,
    )
    touched = {*changed, *(i.file for i in result.impacted)}
    frameworks = {(f.name, f.folder): f for f in (*before.frameworks, *after.frameworks)}
    relevant = tuple(
        f for _, f in sorted(frameworks.items()) if any(_inside(p, f.folder) for p in touched)
    )
    recommended = {t.file for t in result.tests}
    unresolved = tuple(u for u in after.document.unresolved if u.file in touched)
    return result.model_copy(
        update={
            "status": status,
            "base": base,
            "head": head,
            "not_assessed": not_assessed,
            "sensitive": sensitive,
            "hidden": hidden,
            "frameworks": relevant,
            "unresolved": unresolved,
            "runners": tuple(r for r in after.runners if r.file in recommended),
            "stats": after.document.stats,
            "risk": None if status is AnalysisStatus.NOT_ASSESSED else result.risk,
            "confidence": rate_confidence(
                changed, not_assessed, sensitive, relevant, unresolved, result.impacted
            ),
        }
    )


def assess(
    before: IndexDocument,
    after: IndexDocument,
    changes: tuple[Change, ...],
    config: RepoConfig,
    history: History,
    limits: Limits | None = None,
    coverage: Coverage | None = None,
) -> Analysis:
    """Everything that follows from two graphs and the changes between them."""
    old_graph, new_graph = Graph(before), Graph(after)
    impacted, cut_off = _impact(old_graph, new_graph, changes, history, limits or Limits())
    scores = [(c.file, 1.0) for c in changes if not c.id.endswith(":test")]
    scores += [(i.file, i.score) for i in impacted if i.kind not in (NodeKind.TEST, NodeKind.FILE)]
    grouping = Features(config, (before, after))
    features = grouping.affected(scores)
    files = sorted({c.file for c in changes} | {i.file for i in impacted})
    risk, gaps = score_risk(changes, impacted, features, history.files, old_graph, new_graph)
    covering: set[str] = set()
    if coverage:
        # Coverage was recorded before the change, so use the old line numbers.
        ranges: dict[str, list[tuple[int, int]]] = {}
        for change in changes:
            node = old_graph.nodes.get(change.previous_id or change.id)
            if node and node.kind != NodeKind.MODULE:
                ranges.setdefault(node.file, []).append((node.start, node.end))
        tests = [n.id for n in after.nodes if n.kind == NodeKind.TEST]
        covering = tests_covering(coverage, ranges, tests)
    return Analysis(
        status=AnalysisStatus.ASSESSED,
        base="",
        head="",
        changes=changes,
        impacted=impacted,
        cut_off=cut_off,
        risk=risk,
        tests=rank_tests(after.nodes, changes, impacted, covering),
        test_gaps=gaps,
        features=features,
        file_features={f: next(iter(grouping.of(f)), "other") for f in files},
        history=history.files,
        co_changes=history.co_changes,
    )


def _renamed_secrets(
    repo: GitRepo, base: str, head: str, config: RepoConfig
) -> tuple[set[str], dict[str, str]]:
    """Both names of a renamed file when either is sensitive, and every exact copy."""
    names = BlockList(config.sensitive_paths)
    renamed = repo.renames(base, head)
    exact = {
        path for pair in renamed.items() if any(names.blocks(p) for p in pair) for path in pair
    }
    entries = [*repo.tree(base), *repo.tree(head)]
    secret_blobs = {e.blob for e in entries if e.size > 0 and names.blocks(e.path)}
    exact |= {e.path for e in entries if e.blob in secret_blobs}
    return exact, renamed


def _why_not(path: str, config: RepoConfig, skipped: dict[str, SkipReason]) -> str:
    if path in skipped:
        return skipped[path].value
    return "ignored by settings" if is_ignored(path, config) else "file type not analysed"


def _inside(path: str, folder: str) -> bool:
    return folder == "." or PurePosixPath(path).is_relative_to(folder)


def _impact(
    old_graph: Graph,
    new_graph: Graph,
    changes: tuple[Change, ...],
    history: History,
    limits: Limits,
) -> tuple[tuple[Impacted, ...], tuple[str, ...]]:
    """Walk the old graph for what was removed or changed, and the new one for the rest."""
    renamed = {c.previous_id: c.id for c in changes if c.previous_id}
    old = old_graph.impact(
        [c.previous_id or c.id for c in changes if c.kind != ChangeKind.ADDED], limits
    )
    new = new_graph.impact([c.id for c in changes if c.kind != ChangeKind.DELETED], limits)

    best: dict[str, Reach] = dict(new.reached)
    for old_id, reach in old.reached.items():
        current = renamed.get(old_id, old_id)
        known = best.get(current)
        if known is None or reach.score > known.score:
            best[current] = reach
    changed = {c.id for c in changes}
    impacted = []
    for found, reach in best.items():
        node = new_graph.nodes.get(found) or old_graph.nodes[found]
        if (found in changed and node.kind != NodeKind.TEST) or node.kind == NodeKind.FILE:
            continue
        impacted.append(
            Impacted(
                id=found,
                kind=node.kind,
                file=node.file,
                start=node.start,
                score=round(reach.score, 4),
                path=reach.path(),
            )
        )
    impacted += _changed_together(new_graph, history, limits)
    cut_off = {renamed.get(n, n) for n in old.cut_off} | new.cut_off
    return (
        tuple(sorted(impacted, key=lambda i: (-i.score, i.id))),
        tuple(sorted(cut_off - best.keys())),
    )


def _changed_together(graph: Graph, history: History, limits: Limits) -> list[Impacted]:
    """Files that usually change with a changed one. This is a hint, so it goes one hop only."""
    found: dict[str, Impacted] = {}
    confidence = CONFIDENCE[EdgeKind.CO_CHANGES]
    for pair in history.co_changes:
        source = node_id(pair.file, "", NodeKind.FILE)
        if source in graph.nodes and source not in found:
            edge = Edge(
                source=source,
                target=node_id(pair.changed_file, "", NodeKind.FILE),
                kind=EdgeKind.CO_CHANGES,
                file=pair.file,
                line=1,
                confidence=confidence,
            )
            found[source] = Impacted(
                id=source,
                kind=NodeKind.FILE,
                file=pair.file,
                start=1,
                score=round(confidence * limits.hop_factor, 4),
                path=(edge,),
            )
    return list(found.values())
