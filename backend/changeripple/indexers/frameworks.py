"""Find frameworks whose routes, pages and other links we can't analyse yet."""

import json
import re
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from changeripple.core.model import Framework


class _Rule(NamedTuple):
    name: str
    package: str
    missing: str


JAVASCRIPT = (
    _Rule("Angular", "@angular/core", "routes, templates and injected services"),
    _Rule("Vue", "vue", "pages, templates and .vue files"),
    _Rule("Svelte", "svelte", "pages and .svelte files"),
    _Rule("Next.js", "next", "pages, server actions and API routes"),
    _Rule("NestJS", "@nestjs/core", "routes and injected services"),
)
PYTHON = (
    _Rule("Django", "django", "URL routes, views, templates and signals"),
    _Rule("Flask", "flask", "routes and blueprints"),
)
_PYTHON_MANIFEST = re.compile(
    r"^(requirements[^/]*\.(txt|in)|pyproject\.toml|setup\.(py|cfg)|Pipfile)$"
)
_SCRIPT = re.compile(r"\.([cm]?[jt]s|[jt]sx|vue|svelte)$")


def _in_manifest(path: Path) -> list[_Rule]:
    content = path.read_text("utf-8", "replace")
    if path.name == "package.json":
        try:
            data = json.loads(content)
        except ValueError:
            return []
        fields = ("dependencies", "devDependencies", "peerDependencies")
        groups = [data.get(f) for f in fields] if isinstance(data, dict) else []
        names = {name for group in groups if isinstance(group, dict) for name in group}
        return [rule for rule in JAVASCRIPT if rule.package in names]
    return [
        rule
        for rule in PYTHON
        if re.search(rf"(?im)(?:^|[\"'\s]){rule.package}(?=[\s<>=!~\[;,\"']|$)", content)
    ]


def _in_code(path: Path) -> list[_Rule]:
    content = path.read_text("utf-8", "replace")
    if path.suffix == ".py":
        return [
            rule
            for rule in PYTHON
            if re.search(rf"(?m)^\s*(?:from|import) {rule.package}\b", content)
        ]
    return [
        rule
        for rule in JAVASCRIPT
        if re.search(rf"(?:from|import|require\()\s*[\"']{re.escape(rule.package)}[\"'/]", content)
    ]


def detect_frameworks(root: Path, files: Iterable[str]) -> tuple[Framework, ...]:
    """Dependency files are read as text only. Each finding covers the folder it was found in."""
    listed = sorted(files, key=lambda f: (f.count("/"), f))
    found: dict[tuple[str, str], Framework] = {}

    def add(rule: _Rule, file: str) -> None:
        folder = str(PurePosixPath(file).parent)
        scopes = (folder, *map(str, PurePosixPath(folder).parents))
        if not any((rule.name, scope) in found for scope in scopes):
            found[rule.name, folder] = Framework(
                name=rule.name, evidence=file, folder=folder, missing=rule.missing
            )

    for file in listed:
        name = PurePosixPath(file).name
        if name == "package.json" or _PYTHON_MANIFEST.match(name):
            for rule in _in_manifest(root / file):
                add(rule, file)
    for file in listed:
        if file.endswith(".py") or _SCRIPT.search(file):
            for rule in _in_code(root / file):
                add(rule, file)
    return tuple(found[key] for key in sorted(found))
