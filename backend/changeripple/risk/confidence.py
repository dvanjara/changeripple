"""How far the result can be trusted, which is separate from the risk."""

import re
from collections.abc import Collection, Sequence

from changeripple.core.model import (
    Confidence,
    Framework,
    Impacted,
    Level,
    SkippedFile,
    Unresolved,
)

# Files that can't change how the program behaves
_HARMLESS = re.compile(
    r"(?i)(\.(md|mdx|rst|txt|png|jpe?g|gif|svg|ico|webp)|(^|/)(LICENSE|CODEOWNERS|\.gitignore))$"
)
_MANY = 5


def rate_confidence(
    changed: Collection[str],
    not_assessed: Sequence[SkippedFile],
    sensitive: Sequence[str],
    frameworks: Sequence[Framework],
    unresolved: Sequence[Unresolved],
    impacted: Sequence[Impacted],
) -> Confidence:
    reasons: list[str] = []
    severe = False
    skipped = [s.path for s in not_assessed if not _HARMLESS.search(s.path)] + list(sensitive)
    if skipped:
        reasons.append(f"{len(skipped)} changed files were not assessed")
        severe |= len(skipped) > len(changed) / 2
    if frameworks:
        reasons.append(f"frameworks not analysed: {', '.join(f.name for f in frameworks)}")
    near = [u for u in unresolved if u.file in changed]
    if near:
        reasons.append(f"{len(near)} unresolved references in the changed files")
        severe |= any(u.reason == "name not found" for u in near) and len(near) > _MANY
    weak = [i for i in impacted if any(e.confidence < 0.7 for e in i.path)]
    if impacted and len(weak) > len(impacted) / 2:
        reasons.append(f"{len(weak)} of {len(impacted)} affected items rest on weak links")
    level = Level.MEDIUM if reasons else Level.HIGH
    if severe or len(reasons) > 2:
        level = Level.LOW
    return Confidence(level=level, reasons=tuple(reasons))
