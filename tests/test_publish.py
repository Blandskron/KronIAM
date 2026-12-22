"""El script de publicación, sin red ni registro: las órdenes se simulan."""

import json
from pathlib import Path

import build_image
import publish_image
import pytest

COMMIT = "a" * 40
VERSION = build_image.reference().partition(":")[2]


class Fake:
    """Responde como gh y docker. Guarda cada orden."""

    def __init__(self, conclusion: str = "success", arm64: str = "success", **labels: str) -> None:
        self.commands: list[list[str]] = []
        self.conclusion, self.arm64 = conclusion, arm64
        self.labels = {
            "org.opencontainers.image.version": VERSION,
            "org.opencontainers.image.revision": COMMIT,
        } | labels

    def __call__(self, command: list[str]) -> str:
        self.commands.append(command)
        match command[:3]:
            case ["gh", "run", "list"]:
                return json.dumps([{"databaseId": 7, "status": "completed"}])
            case ["gh", "run", "view"]:
                jobs = [
                    {"name": "image (amd64, ubuntu-24.04)", "conclusion": "success"},
                    {"name": "image (arm64, ubuntu-24.04-arm)", "conclusion": self.arm64},
                ]
                return json.dumps({"headSha": COMMIT, "conclusion": self.conclusion, "jobs": jobs})
            case ["gh", "run", "download"]:
                folder = Path(command[command.index("--dir") + 1])
                folder.mkdir(parents=True)
                (folder / "sbom.cdx.json").write_text("{}")
                return ""
            case ["docker", "image", "inspect"]:
                arch = command[3].rpartition("-")[2]
                return json.dumps([{"Architecture": arch, "Config": {"Labels": self.labels}}])
        return ""

    def pushed(self) -> list[list[str]]:
        return [c for c in self.commands if c[:2] in (["docker", "push"], ["docker", "buildx"])]


@pytest.fixture(autouse=True)
def committed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_image, "revision", lambda: COMMIT)
    monkeypatch.setattr(build_image, "containerd_store", lambda: True)


def publish(fake: Fake, answer: str = "blandskron/kroniam:" + VERSION, **kwargs: object) -> int:
    defaults: dict[str, object] = {"ask": lambda _: answer, "interactive": lambda: True}
    return publish_image.main(
        ["--repository", "blandskron/kroniam"],
        call=fake,
        **(defaults | kwargs),  # type: ignore[arg-type]
    )


def test_publishes_the_index_of_both_after_typing_the_tag() -> None:
    fake = Fake()

    assert publish(fake) == 0

    tag = f"blandskron/kroniam:{VERSION}"
    assert ["docker", "push", f"{tag}-amd64"] in fake.commands
    assert ["docker", "push", f"{tag}-arm64"] in fake.commands
    create = next(c for c in fake.commands if c[:4] == ["docker", "buildx", "imagetools", "create"])
    assert create[create.index("--tag") + 1] == tag
    assert create[-2:] == [f"{tag}-amd64", f"{tag}-arm64"]
    assert not any("latest" in part for c in fake.commands for part in c)


@pytest.mark.parametrize("answer", ["", "s", "sí", "blandskron/kroniam:latest"])
def test_nothing_is_published_without_the_exact_tag(answer: str) -> None:
    fake = Fake()

    assert publish(fake, answer) == 1
    assert fake.pushed() == []


def test_nothing_is_published_without_a_terminal() -> None:
    fake = Fake()

    assert publish(fake, interactive=lambda: False) == 1
    assert fake.commands == []


@pytest.mark.parametrize(
    ("given", "published"),
    [(f"blandskron/kroniam:{VERSION}", True), ("blandskron/kroniam:latest", False), ("", False)],
)
def test_the_owner_can_give_the_exact_tag_beforehand(given: str, published: bool) -> None:
    fake = Fake()

    code = publish_image.main(
        ["--repository", "blandskron/kroniam", "--confirm", given],
        call=fake,
        ask=lambda _: pytest.fail("no pregunta"),
        interactive=lambda: False,
    )

    assert code == (0 if published else 1)
    assert bool(fake.pushed()) is published


@pytest.mark.parametrize(
    "fake",
    [
        Fake(conclusion="failure"),
        Fake(arm64="failure"),
        Fake(**{"org.opencontainers.image.revision": "b" * 40}),
        Fake(**{"org.opencontainers.image.version": "0.0.1"}),
    ],
    ids=["ci-failed", "arm64-failed", "other-commit", "other-version"],
)
def test_only_what_the_ci_tested_from_this_commit(fake: Fake) -> None:
    assert publish(fake) == 1
    assert fake.pushed() == []


def test_a_dirty_tree_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_image, "revision", lambda: COMMIT + "-dirty")
    fake = Fake()

    assert publish(fake) == 1
    assert fake.commands == []


def test_the_build_carries_oci_metadata() -> None:
    command = build_image.command("kroniam:1.2.3", "linux/arm64", sbom=True)

    assert "VERSION=1.2.3" in command
    assert f"REVISION={COMMIT}" in command
    assert any(part.startswith("CREATED=") for part in command)
    assert command[command.index("--platform") + 1] == "linux/arm64"
    assert command[command.index("--attest") + 1] == "type=sbom"
