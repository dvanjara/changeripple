import pytest

from changeripple.core import masking
from changeripple.core.masking import MASK, mask, safe_snippet
from changeripple.core.model import Unresolved

# Built from parts, so secret scanners don't flag this file.
BODY = "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6"


@pytest.mark.parametrize(
    "secret",
    [
        "sk-or-v1-" + BODY,
        "sk-proj-" + BODY[:12] + "-" + BODY[12:],
        "sk-ant-" + "api03-" + BODY,
        "gh" + "p_" + BODY,
        "github" + "_pat_" + BODY,
        "AK" + "IAIOSFODNN7EXAMPLE",
        "xo" + "xb-123456789012-" + BODY,
        "eyJ" + BODY + "." + BODY + "." + BODY,
        "-----BEGIN RSA " + "PRIVATE KEY-----\n" + BODY + "\n-----END RSA " + "PRIVATE KEY-----",
        "-----BEGIN " + "PRIVATE KEY-----\n" + BODY,
    ],
)
def test_known_secret_formats_are_masked(secret: str) -> None:
    masked = mask(f"client.call({secret})")

    assert MASK in masked
    assert BODY[:10] not in masked
    assert masked.startswith("client.call(")


@pytest.mark.parametrize(
    "code",
    [
        'password = "hunter22"',
        "DB_PASSWORD: str = 'hunter22'",
        '{"api_key": "hunter22"}',
        "const clientSecret = `hunter22`",
        'os.environ["AUTH_TOKEN"] = "hunter22"',
        "postgresql://admin:hunter22@db:5432/app",
        'headers = {"Authorization": "Bearer hunter22hunter22"}',
    ],
)
def test_secrets_in_assignments_and_urls_are_masked(code: str) -> None:
    assert "hunter22" not in mask(code)
    assert MASK in mask(code)


def test_random_looking_strings_are_masked() -> None:
    assert mask(f'connect("{BODY}")') == f'connect("{MASK}")'


@pytest.mark.parametrize(
    "code",
    [
        "obj[name]()",
        "token = get_token(user)",
        "reset_password(token=token, new_password=new_password)",
        'fetch("/api/v1/items/")',
        'import { getUserPasswordResetHandler } from "@/components/user/reset"',
        "commit = '0123456789abcdef0123456789abcdef01234567'",
    ],
)
def test_ordinary_code_is_unchanged(code: str) -> None:
    assert mask(code) == code


def test_a_secret_is_masked_before_the_text_is_shortened() -> None:
    snippet = safe_snippet("x" * 110 + " sk-or-v1-" + BODY)

    assert "sk-or" not in snippet


def test_text_is_left_out_when_masking_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_: str) -> str:
        raise RuntimeError

    monkeypatch.setattr(masking, "mask", broken)

    assert safe_snippet("password = 'hunter22'") == ""


def test_the_unresolved_list_never_holds_a_secret() -> None:
    item = Unresolved.model_validate(
        {"file": "a.py", "line": 3, "text": f"call('sk-or-v1-{BODY}')", "reason": "dynamic"}
    )

    assert BODY not in item.model_dump_json()
    assert (item.file, item.line) == ("a.py", 3)
