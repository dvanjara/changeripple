"""The one list of files that are never opened (PLAN.md, section 20)."""

import unicodedata
from collections.abc import Iterable
from pathlib import PurePosixPath

BUILT_IN = (
    # Environment files, keys and certificates
    ".env*", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.ppk", "*.kdbx",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "secrets",
    # Known credential files
    ".npmrc", ".pypirc", ".netrc", "_netrc", ".pgpass", ".htpasswd", ".git-credentials",
    ".aws", ".ssh", ".gnupg", ".kube", "kubeconfig", "**/.docker/config.json",
    "credentials.json", "client_secret*.json", "service-account*.json", "service_account*.json",
    "*.tfstate", "*.tfstate.backup", "*.tfvars",
    # Data dumps
    "*.dump", "*.sql.gz", "*.sql.zip", "*.bak", "*.sqlite", "*.sqlite3", "*.db",
)  # fmt: skip


def _normalise(text: str) -> str:
    return unicodedata.normalize("NFC", text).replace("\\", "/").casefold()


class BlockList:
    """Built-in patterns plus the repository's own. There is no way to remove a pattern.

    A pattern without a slash matches a file or folder name at any depth. A pattern with a
    slash matches from the repository root, and `**` covers any number of folders. When a
    folder matches, everything inside it is blocked. `exact` holds single paths, such as the
    new name of a renamed sensitive file.
    """

    def __init__(self, extra: Iterable[str] = (), exact: Iterable[str] = ()) -> None:
        self._exact = frozenset(exact)
        names: list[str] = []
        paths: list[str] = []
        for pattern in (*BUILT_IN, *extra):
            cleaned = _normalise(pattern).strip().removeprefix("./").rstrip("/")
            if cleaned:
                (paths if "/" in cleaned else names).append(cleaned)
        self._names = tuple(names)
        self._paths = tuple(p.lstrip("/") for p in paths)

    def blocks(self, path: str) -> bool:
        if path in self._exact:
            return True
        whole = PurePosixPath(_normalise(path))
        for candidate in (whole, *whole.parents):
            if any(PurePosixPath(candidate.name).full_match(p) for p in self._names):
                return True
            if any(candidate.full_match(p) for p in self._paths):
                return True
        return False
