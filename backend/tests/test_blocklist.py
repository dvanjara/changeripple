import pytest

from changeripple.core.blocklist import BlockList


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.production",
        "frontend/.env",
        "Backend/.ENV.Local",
        "certs/server.pem",
        "certs/SERVER.PEM",
        "deploy/tls.key",
        "a/b/Secrets/readme.txt",
        "secrets/db.py",
        "home/.aws/credentials",
        "docker/.docker/config.json",
        "backups/prod.sql.gz",
        "windows\\style\\.env",
    ],
)
def test_sensitive_files_are_blocked_at_any_depth_and_case(path: str) -> None:
    assert BlockList().blocks(path)


@pytest.mark.parametrize(
    "path",
    [
        "app/password_reset.py",
        "src/secret_santa.ts",
        "src/secretsManager.ts",
        "app/environment.ts",
        "src/keyboard.key.ts",
        "app/tokens.py",
        "docs/env.md",
        "config.json",
    ],
)
def test_ordinary_code_is_not_blocked(path: str) -> None:
    assert not BlockList().blocks(path)


def test_owners_can_add_paths() -> None:
    blocks = BlockList(["config/private/**", "/internal/", "*.secret"]).blocks

    assert blocks("config/private/a/b.py")
    assert blocks("Config/Private/a.py")
    assert blocks("internal/tool.py")
    assert blocks("deep/down/x.secret")
    assert not blocks("other/config/private/a.py")


def test_owners_cannot_remove_built_in_paths() -> None:
    assert BlockList(["!.env", "", "!*.pem"]).blocks(".env")
