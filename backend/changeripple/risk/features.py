"""Group code into features, from the repository's settings or from its routes and folders."""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import PurePosixPath

from changeripple.core.config import RepoConfig
from changeripple.core.model import FeatureImpact, IndexDocument, NodeKind

_COMMON_PREFIX = re.compile(r"^(api|rest|v\d+|_layout)$")


def _from_url(name: str) -> str:
    path = name.split(" ", 1)[-1]
    parts = [p for p in path.split("/") if p and not _COMMON_PREFIX.match(p) and "{" not in p]
    return parts[0] if parts else "home"


class Features:
    def __init__(self, config: RepoConfig, documents: Iterable[IndexDocument]) -> None:
        self._config = config
        by_file: defaultdict[str, Counter[str]] = defaultdict(Counter)
        for document in documents:
            for node in document.nodes:
                if node.kind in (NodeKind.ROUTE, NodeKind.PAGE):
                    name = node.id[len(node.file) + 1 :].rsplit(":", 1)[0]
                    by_file[node.file][_from_url(name)] += 1
        # The most common name wins, then the first by alphabet.
        self._routes = {f: min(c, key=lambda n: (-c[n], n)) for f, c in by_file.items()}

    def of(self, file: str) -> tuple[str, ...]:
        if self._config.features:
            return tuple(
                name
                for name, patterns in sorted(self._config.features.items())
                if any(PurePosixPath(file).full_match(p) for p in patterns)
            )
        folder = file.split("/")[0] if "/" in file else "(top level)"
        return (self._routes.get(file, folder),)

    def affected(self, scores: Iterable[tuple[str, float]]) -> tuple[FeatureImpact, ...]:
        """`scores` holds the file and path score of each changed or impacted symbol."""
        best: defaultdict[str, float] = defaultdict(float)
        count: Counter[str] = Counter()
        for file, score in scores:
            for name in self.of(file):
                best[name] = max(best[name], score)
                count[name] += 1
        critical = set(self._config.critical_features)
        return tuple(
            FeatureImpact(
                name=name, score=round(best[name], 4), nodes=count[name], critical=name in critical
            )
            for name in sorted(best, key=lambda n: (-best[n], n))
        )
