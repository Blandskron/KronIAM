from pathlib import Path

import pytest

from core.config import Config, ConfigurationError, Profile, is_trusted, load

POSTGRES = "postgresql://kroniam:clave-centinela@db.example.org/kroniam"
PRODUCTION = {
    "KRONIAM_PROFILE": "production",
    "KRONIAM_PUBLIC_URL": "https://id.example.org",
    "KRONIAM_DATABASE_URL": POSTGRES,
}


def problems(env: dict[str, str]) -> list[str]:
    with pytest.raises(ConfigurationError) as caught:
        load(env)
    return caught.value.problems


def test_defaults_are_local_and_closed() -> None:
    config = load({})

    assert config.profile is Profile.LOCAL
    assert config.public_url is None
    assert config.allowed_hosts == ("localhost", "127.0.0.1", "[::1]")
    assert config.trusted_proxies == ()
    assert config.database["ENGINE"].endswith("sqlite3")


def test_valid_production() -> None:
    config = load(PRODUCTION)

    assert config.allowed_hosts == ("id.example.org",)
    assert config.database["PASSWORD"] == "clave-centinela"


@pytest.mark.parametrize(
    "name",
    [
        "KRONIAM_PROFILE",
        "KRONIAM_PUBLIC_URL",
        "KRONIAM_DATABASE_URL",
        "KRONIAM_TRUSTED_PROXIES",
        "KRONIAM_LOG_LEVEL",
        "KRONIAM_DATA_DIR",
        "KRONIAM_MASTER_KEY",
        "KRONIAM_SECRET_KEY",
        "KRONIAM_SETUP_CODE",
    ],
)
def test_value_and_file_together_are_rejected(name: str) -> None:
    found = problems({name: "x", f"{name}_FILE": "/run/secrets/x"})

    assert found == [f"{name} y {name}_FILE están definidas a la vez; deja solo una."]


def test_value_from_file(tmp_path: Path) -> None:
    file = tmp_path / "url"
    file.write_text(POSTGRES + "\n", encoding="utf-8")

    config = load({"KRONIAM_DATABASE_URL_FILE": str(file), "KRONIAM_DATABASE_URL": ""})

    assert config.database["NAME"] == "kroniam"


@pytest.mark.parametrize("content", [None, "", "\n"])
def test_missing_or_empty_file_is_rejected(tmp_path: Path, content: str | None) -> None:
    file = tmp_path / "url"
    if content is not None:
        file.write_text(content, encoding="utf-8")

    assert len(problems({"KRONIAM_DATABASE_URL_FILE": str(file)})) == 1


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"KRONIAM_PUBLIC_URL": ""}, "exige KRONIAM_PUBLIC_URL"),
        ({"KRONIAM_PUBLIC_URL": "http://localhost:8080"}, "exige KRONIAM_PUBLIC_URL"),
        ({"KRONIAM_PUBLIC_URL": "http://id.example.org"}, "debe usar https"),
        ({"KRONIAM_DATABASE_URL": ""}, "exige PostgreSQL"),
    ],
)
def test_production_rejects_http_and_sqlite(change: dict[str, str], text: str) -> None:
    found = problems(PRODUCTION | change)

    assert len(found) == 1
    assert text in found[0]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://ID.Example.org/", "https://id.example.org"),
        ("https://id.example.org:443", "https://id.example.org"),
        ("https://id.example.org:8443", "https://id.example.org:8443"),
        ("http://localhost:8080", "http://localhost:8080"),
        ("http://[::1]:8080", "http://[::1]:8080"),
    ],
)
def test_public_url_is_normalized(value: str, expected: str) -> None:
    assert load({"KRONIAM_PUBLIC_URL": value}).public_url == expected


@pytest.mark.parametrize(
    "value",
    [
        "id.example.org",
        "ftp://id.example.org",
        "http://id.example.org",
        "http://192.168.1.5:8080",
        "https://",
        "https://*",
        "https://*.example.org",
        "https://.example.org",
        "https://id.example.org:puerto",
        "https://ana:clave@id.example.org",
        "https://id.example.org/iam",
        "https://id.example.org?x=1",
        "https://id.example.org#x",
        "https://id example.org",
    ],
)
def test_invalid_public_url_is_rejected(value: str) -> None:
    assert len(problems({"KRONIAM_PUBLIC_URL": value})) == 1


def test_the_internal_address_is_another_host() -> None:
    config = load({"KRONIAM_INTERNAL_URL": "http://kroniam:8000/", **PRODUCTION})
    assert (config.internal_url, config.internal_host) == ("http://kroniam:8000", "kroniam")
    assert config.allowed_hosts == ("id.example.org", "kroniam")
    assert load({}).internal_url is None


@pytest.mark.parametrize(
    "value",
    ["kroniam:8000", "ftp://kroniam", "http://kroniam/oauth", "http://*", "http://a@kroniam"],
)
def test_invalid_internal_url_is_rejected(value: str) -> None:
    assert len(problems({"KRONIAM_INTERNAL_URL": value})) == 1


@pytest.mark.parametrize(
    ("public", "internal"),
    [(None, "http://localhost:8000"), ("https://id.example.org", "http://id.example.org:8000")],
)
def test_the_internal_address_cannot_share_the_public_name(
    public: str | None, internal: str
) -> None:
    env = {"KRONIAM_INTERNAL_URL": internal} | ({"KRONIAM_PUBLIC_URL": public} if public else {})
    assert problems(env) == ["KRONIAM_INTERNAL_URL debe usar un nombre distinto del público."]


@pytest.mark.parametrize("value", ["*", "0.0.0.0/0", "::/0", "10.0.0.1/8", "proxy", "10.0.0.1 ::1"])
def test_invalid_proxies_are_rejected(value: str) -> None:
    assert len(problems({"KRONIAM_TRUSTED_PROXIES": value})) == 1


def test_trusted_proxies() -> None:
    networks = load({"KRONIAM_TRUSTED_PROXIES": "10.0.0.0/8, 2001:db8::1"}).trusted_proxies

    assert is_trusted("10.1.2.3", networks)
    assert is_trusted("::ffff:10.1.2.3", networks)
    assert is_trusted("2001:db8::1", networks)
    assert not is_trusted("192.0.2.1", networks)
    assert not is_trusted("", networks)


def test_database_url_is_decoded() -> None:
    url = "postgresql://us%40er:p%2Fw%3A@[::1]:6432/base%20uno?sslmode=require"

    database = load({"KRONIAM_DATABASE_URL": url}).database

    assert database["USER"] == "us@er"
    assert database["PASSWORD"] == "p/w:"
    assert (database["HOST"], database["PORT"]) == ("::1", 6432)
    assert database["NAME"] == "base uno"
    assert database["OPTIONS"] == {"connect_timeout": "5", "sslmode": "require"}


@pytest.mark.parametrize(
    "value",
    [
        "mysql://u:clave-centinela@h/d",
        "sqlite:///x",
        "postgresql:///d",
        "postgresql://u:clave-centinela@h",
        "postgresql://u:clave-centinela@h:x/d",
        "postgresql://u:clave-centinela@h/d?service=x",
    ],
)
def test_invalid_database_url_does_not_reveal_it(value: str) -> None:
    found = problems({"KRONIAM_DATABASE_URL": value})

    assert len(found) == 1
    assert "centinela" not in found[0]


def test_all_problems_are_reported_together() -> None:
    env = {"KRONIAM_PROFILE": "x", "KRONIAM_LOG_LEVEL": "x", "KRONIAM_PUBLIC_URL": "x"}

    assert len(problems(env)) == 3


def test_representation_hides_secrets() -> None:
    names = ("KRONIAM_MASTER_KEY", "KRONIAM_SECRET_KEY", "KRONIAM_SETUP_CODE")
    secrets = dict.fromkeys(names, "centinela")
    config: Config = load(PRODUCTION | secrets)

    assert "centinela" not in repr(config)
