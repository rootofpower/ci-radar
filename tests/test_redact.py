import pytest

from ci_radar.redact import redact_json, redact_text


# Secrets are assembled from parts so that secret scanners do not flag this file.
@pytest.mark.parametrize(
    "secret",
    [
        "gh" + "p_" + "a1B2" * 9,
        "gh" + "s_" + "a1B2" * 9,
        "github" + "_pat_" + "a1B2" * 10,
        "AKI" + "A" + "ABCDEFGH12345678",
        "ey" + "JhbGciOi.ey" + "JzdWIiOi.c2ln-_",
        "dev@example.com",
        "1234+dev@users.noreply.github.com",
        "QUJD" * 40 + "==",
    ],
)
def test_secrets_and_emails_are_removed(secret: str):
    assert redact_text(f"before {secret} after") == "before [REDACTED] after"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("password=hunter2 next", "password=[REDACTED] next"),
        ("DB_PASSWORD: hunter2", "DB_PASSWORD: [REDACTED]"),
        ("?access_token=abc&page=2", "?access_token=[REDACTED]&page=2"),
    ],
)
def test_assignments_keep_the_key(text: str, expected: str):
    assert redact_text(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Run actions/checkout@v7.0.1",
        "db5d6c454edd25f3a02b4ceea1b03a4c28241874",
        "https://api.github.com/repos/example-org/shop/actions/runs/1/attempts/2/jobs",
        "refresh the token cache",
    ],
)
def test_ordinary_text_is_kept(text: str):
    assert redact_text(text) == text


def test_json_is_redacted_at_every_level_and_nul_is_dropped():
    document = {"a": [{"email": "dev@example.com"}, 1, None, True], "b": "x\x00y"}

    assert redact_json(document) == {"a": [{"email": "[REDACTED]"}, 1, None, True], "b": "xy"}
