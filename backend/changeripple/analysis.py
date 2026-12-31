"""The full analysis of a change, used by the command line and the service."""

from dataclasses import dataclass
from pathlib import PurePosixPath

from changeripple.changes.detect import detect_changes
from changeripple.core.blocklist import BlockList
from changeripple.core.config import RepoConfig
from changeripple.core.model import (
    Analysis,
    AnalysisStatus,
    Change,
    ChangeKind,
    Framework,
    Impacted,
    IndexDocument,
    NodeKind,
    SkippedFile,
)
from changeripple.graph.traverse import Graph, Limits, Reach
from changeripple.indexers.frameworks import detect_frameworks
from changeripple.indexers.repository import index_repository, is_code, is_ignored
from changeripple.vcs.git import GitRepo
from changeripple.vcs.workcopy import SkipReason, WorkCopy, load_config, work_copy


@dataclass(frozen=True)
class Snapshot:
    commit: str
    document: IndexDocument
    frameworks: tuple[Framework, ...]
    skipped: dict[str, SkipReason]


def snapshot(repo: GitRepo, commit: str, config: RepoConfig, block_list: BlockList) -> Snapshot:
    with work_copy(repo, commit, block_list) as copy:
        return Snapshot(
            copy.commit,
            index_repository(copy, config),
            detect_frameworks(copy.root, _considered(copy, config)),
            copy.skipped,
        )


def _considered(copy: WorkCopy, config: RepoConfig) -> list[str]:
    return [f for f in copy.files if not is_ignored(f, config)]


def index_commit(repo: GitRepo, ref: str) -> Snapshot:
    commit = repo.commit(ref)
    config = load_config(repo, commit)
    return snapshot(repo, commit, config, BlockList(config.sensitive_paths))


def analyze(repo: GitRepo, base_ref: str, head_ref: str, limits: Limits | None = None) -> Analysis:
    head = repo.commit(head_ref)
    base = repo.merge_base(base_ref, head)
    # Settings come from the base branch, so a pull request can't weaken its own rules.
    config = load_config(repo, repo.commit(base_ref))
    block_list, renamed = _with_renamed_secrets(repo, base, head, config)

    old_files = {e.path: (e.blob, e.mode) for e in repo.tree(base)}
    new_files = {e.path: (e.blob, e.mode) for e in repo.tree(head)}
    changed = sorted(
        p for p in old_files.keys() | new_files.keys() if old_files.get(p) != new_files.get(p)
    )
    sensitive = tuple(p for p in changed if block_list.blocks(p))
    readable = [p for p in changed if p not in sensitive]
    if not any(is_code(p) and not is_ignored(p, config) for p in readable):
        return Analysis(
            status=AnalysisStatus.NOT_ASSESSED,
            base=base,
            head=head,
            not_assessed=tuple(
                SkippedFile(path=p, reason=_why_not(p, config, {})) for p in readable
            ),
            sensitive=sensitive,
        )

    before = snapshot(repo, base, config, block_list)
    after = snapshot(repo, head, config, block_list)
    skipped = {**before.skipped, **after.skipped}
    not_assessed = tuple(
        SkippedFile(path=p, reason=_why_not(p, config, skipped))
        for p in readable
        if not is_code(p) or is_ignored(p, config) or p in skipped
    )
    changes = detect_changes(before.document, after.document, renamed)
    impacted, cut_off = _impact(before.document, after.document, changes, limits)
    if len(not_assessed) + len(sensitive) == len(changed):
        status = AnalysisStatus.NOT_ASSESSED
    else:
        status = AnalysisStatus.ASSESSED if changes else AnalysisStatus.NO_IMPACT

    touched = {*changed, *(i.file for i in impacted)}
    frameworks = {(f.name, f.folder): f for f in (*before.frameworks, *after.frameworks)}
    return Analysis(
        status=status,
        base=base,
        head=head,
        changes=changes,
        impacted=impacted,
        cut_off=cut_off,
        not_assessed=not_assessed,
        sensitive=sensitive,
        frameworks=tuple(
            f for _, f in sorted(frameworks.items()) if any(_inside(p, f.folder) for p in touched)
        ),
        unresolved=tuple(u for u in after.document.unresolved if u.file in touched),
        stats=after.document.stats,
    )


def _with_renamed_secrets(
    repo: GitRepo, base: str, head: str, config: RepoConfig
) -> tuple[BlockList, dict[str, str]]:
    """Block both names of a renamed file when either is sensitive, and any exact copy."""
    names = BlockList(config.sensitive_paths)
    renamed = repo.renames(base, head)
    exact = {
        path for pair in renamed.items() if any(names.blocks(p) for p in pair) for path in pair
    }
    entries = [*repo.tree(base), *repo.tree(head)]
    secret_blobs = {e.blob for e in entries if e.size > 0 and names.blocks(e.path)}
    exact |= {e.path for e in entries if e.blob in secret_blobs}
    return BlockList(config.sensitive_paths, exact), renamed


def _why_not(path: str, config: RepoConfig, skipped: dict[str, SkipReason]) -> str:
    if path in skipped:
        return skipped[path].value
    return "ignored by settings" if is_ignored(path, config) else "file type not analysed"


def _inside(path: str, folder: str) -> bool:
    return folder == "." or PurePosixPath(path).is_relative_to(folder)


def _impact(
    before: IndexDocument,
    after: IndexDocument,
    changes: tuple[Change, ...],
    limits: Limits | None,
) -> tuple[tuple[Impacted, ...], tuple[str, ...]]:
    """Walk the old graph for what was removed or changed, and the new one for the rest."""
    old_graph, new_graph = Graph(before), Graph(after)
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
    for node_id, reach in best.items():
        node = new_graph.nodes.get(node_id) or old_graph.nodes[node_id]
        if node_id in changed and node.kind != NodeKind.TEST:
            continue
        if node.kind == NodeKind.FILE:
            continue
        impacted.append(
            Impacted(
                id=node_id,
                kind=node.kind,
                file=node.file,
                start=node.start,
                score=round(reach.score, 4),
                path=reach.path(),
            )
        )
    cut_off = {renamed.get(n, n) for n in old.cut_off} | new.cut_off
    return (
        tuple(sorted(impacted, key=lambda i: (-i.score, i.id))),
        tuple(sorted(cut_off - best.keys())),
    )
