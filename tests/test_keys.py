import json
import os
import stat
import string
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from kroniam.core import keys
from kroniam.core.config import Config, ConfigurationError, load
from kroniam.core.crypto import DecryptionError, Key, Keyring

SECRET = "s" * 60


def config(folder: Path, **extra: str) -> Config:
    return load({"KRONIAM_DATA_DIR": str(folder), **extra})


def unused() -> bool:
    return False


def used() -> bool:
    return True


# Creación y carga


def test_keys_are_created_once(tmp_path: Path) -> None:
    assert keys.load(config(tmp_path)) is None

    created = keys.ensure(config(tmp_path), unused)

    assert keys.ensure(config(tmp_path), used) == created
    assert keys.load(config(tmp_path)) == created
    assert len(created.secret) >= keys.SECRET_MIN_LENGTH
    names = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()}
    assert names == {"keys/master.key", "keys/secret.key", "instance.json"}


def test_each_installation_has_its_own_keys(tmp_path: Path) -> None:
    folders = [tmp_path / "a", tmp_path / "b"]
    for folder in folders:
        folder.mkdir()
    first, second = (keys.ensure(config(folder), unused) for folder in folders)

    assert first.master != second.master
    assert first.secret != second.secret


def test_instance_file_has_no_secrets(tmp_path: Path) -> None:
    keys.ensure(config(tmp_path), unused)

    identity = json.loads((tmp_path / "instance.json").read_text(encoding="utf-8"))

    assert set(identity) == {"version", "instance_id", "created_at"}


@pytest.mark.skipif(os.name != "posix", reason="Windows no usa permisos POSIX")
def test_permissions(tmp_path: Path) -> None:
    keys.ensure(config(tmp_path), unused)
    folder = tmp_path / "keys"

    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert {stat.S_IMODE(p.stat().st_mode) for p in folder.iterdir()} == {0o600}

    (folder / "master.key").chmod(0o644)
    with pytest.raises(ConfigurationError, match="0600"):
        keys.load(config(tmp_path))


def test_concurrent_threads_get_the_same_keys(tmp_path: Path) -> None:
    workers = 8
    for attempt in range(25):
        folder = tmp_path / str(attempt)
        folder.mkdir()
        barrier = Barrier(workers)

        def create(folder: Path = folder, barrier: Barrier = barrier) -> keys.Keys:
            barrier.wait()
            return keys.ensure(config(folder), unused)

        with ThreadPoolExecutor(workers) as pool:
            found = [f.result() for f in [pool.submit(create) for _ in range(workers)]]
        assert all(item == found[0] for item in found)


def test_concurrent_processes_get_the_same_keys(tmp_path: Path) -> None:
    code = (
        "import os, sys; from kroniam.core import keys; from kroniam.core.config import load;"
        "sys.stdin.read(1);"
        "k = keys.ensure(load(os.environ), lambda: False);"
        "print(k.master.keys[0].id, hash(k.secret))"
    )
    env = os.environ | {"KRONIAM_DATA_DIR": str(tmp_path), "PYTHONHASHSEED": "0"}
    env = {k: v for k, v in env.items() if k not in {"KRONIAM_MASTER_KEY", "KRONIAM_SECRET_KEY"}}
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", code],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(4)
    ]
    for process in processes:
        assert process.stdin
        process.stdin.write("x")
        process.stdin.flush()
    outputs = {process.communicate(timeout=60)[0] for process in processes}

    assert len(outputs) == 1
    assert outputs != {""}


@pytest.mark.parametrize("name", ["master.key", "secret.key"])
@pytest.mark.parametrize("evidence", ["database", "instance"])
def test_lost_key_is_not_replaced(tmp_path: Path, name: str, evidence: str) -> None:
    keys.ensure(config(tmp_path), unused)
    (tmp_path / "keys" / name).unlink()
    if evidence == "database":
        (tmp_path / "instance.json").unlink()

    with pytest.raises(ConfigurationError, match="falta alguna de sus claves"):
        keys.ensure(config(tmp_path), used if evidence == "database" else unused)

    assert not (tmp_path / "keys" / name).exists()


def test_keys_created_by_another_process_meanwhile_are_used(tmp_path: Path) -> None:
    def other_process_starts() -> bool:
        keys.ensure(config(tmp_path), unused)
        return True

    assert keys.ensure(config(tmp_path), other_process_starts) == keys.load(config(tmp_path))


def test_mounted_keys_leave_none_in_the_volume(tmp_path: Path) -> None:
    file = tmp_path / "mounted"
    key = Key.generate()
    file.write_text(key.encode() + "\n", encoding="ascii")
    mounted = {"KRONIAM_MASTER_KEY_FILE": str(file), "KRONIAM_SECRET_KEY": SECRET}

    found = keys.ensure(config(tmp_path, **mounted), used)

    assert found.master.keys == (key,)
    assert found.secret == SECRET
    assert not (tmp_path / "keys").exists()


def test_previous_secret_key_is_kept_as_fallback(tmp_path: Path) -> None:
    mounted = {
        "KRONIAM_MASTER_KEY": Key.generate().encode(),
        "KRONIAM_SECRET_KEY": f"{'n' * 60}\n{SECRET}",
    }

    found = keys.load(config(tmp_path, **mounted))

    assert found
    assert (found.secret, found.secret_fallbacks) == ("n" * 60, (SECRET,))


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("master.key", ""),
        ("master.key", "centinela"),
        ("master.key", "Y2VudGluZWxh"),
        ("secret.key", ""),
        ("secret.key", "centinela"),
    ],
)
def test_invalid_key_stops_without_revealing_it(tmp_path: Path, name: str, content: str) -> None:
    keys.ensure(config(tmp_path), unused)
    (tmp_path / "keys" / name).write_text(content, encoding="ascii")

    with pytest.raises(ConfigurationError) as caught:
        keys.ensure(config(tmp_path), unused)

    assert "no es válida" in str(caught.value)
    assert "centinela" not in str(caught.value)


def test_missing_data_directory_is_not_created(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="KRONIAM_DATA_DIR"):
        keys.ensure(config(tmp_path / "ausente"), unused)

    assert not (tmp_path / "ausente").exists()


def test_representation_hides_the_keys(tmp_path: Path) -> None:
    found = keys.ensure(config(tmp_path), unused)

    assert found.secret not in repr(found)
    assert repr(found.master.keys[0].material) not in repr(found)
    assert found.master.keys[0].encode() not in repr(found)


# Cifrado

OLD, NEW = Key.generate(), Key.generate()


def test_encryption_round_trip() -> None:
    ring = Keyring((OLD,))
    value = ring.encrypt("señal secreta", context="smtp.password")

    assert ring.decrypt(value, context="smtp.password") == "señal secreta"
    assert "secreta" not in value
    assert value != ring.encrypt("señal secreta", context="smtp.password")


def test_rotation_reads_the_previous_key_and_writes_with_the_new_one() -> None:
    old_value = Keyring((OLD,)).encrypt("x", context="c")
    ring = Keyring((NEW, OLD))
    new_value = ring.encrypt("x", context="c")

    assert ring.decrypt(old_value, context="c") == "x"
    assert ring.needs_rotation(old_value)
    assert not ring.needs_rotation(new_value)
    assert Keyring((NEW,)).decrypt(new_value, context="c") == "x"
    with pytest.raises(DecryptionError, match="Falta la clave"):
        Keyring((NEW,)).decrypt(old_value, context="c")


def test_every_altered_character_is_detected() -> None:
    ring = Keyring((OLD,))
    value = ring.encrypt("0123456789", context="c")

    for index, original in enumerate(value):
        altered = value[:index] + ("A" if original != "A" else "B") + value[index + 1 :]
        with pytest.raises(DecryptionError):
            ring.decrypt(altered, context="c")


def test_only_one_encoding_is_accepted() -> None:
    ring = Keyring((OLD,))
    alphabet = string.ascii_uppercase + string.ascii_lowercase + string.digits + "-_"
    value = ring.encrypt("0123456789", context="c")
    assert value.endswith("=")
    assert value[-2] != "="
    # Mismo contenido, con uno de los bits que base64 descarta.
    altered = value[:-2] + alphabet[alphabet.index(value[-2]) + 1] + "="

    with pytest.raises(DecryptionError):
        ring.decrypt(altered, context="c")


@pytest.mark.parametrize(
    "alter",
    [
        lambda v: v[:-4],
        lambda v: v + "AAAA",
        lambda v: v.rsplit(".", 1)[0] + ".",
        lambda v: v.replace(OLD.id, NEW.id),
        lambda v: "texto en claro",
        lambda v: "",
    ],
)
def test_malformed_value_has_no_plaintext_alternative(alter: Callable[[str], str]) -> None:
    ring = Keyring((OLD, NEW))
    value = ring.encrypt("x", context="c")

    with pytest.raises(DecryptionError):
        ring.decrypt(alter(value), context="c")


def test_value_is_bound_to_its_context() -> None:
    ring = Keyring((OLD,))

    with pytest.raises(DecryptionError):
        ring.decrypt(ring.encrypt("x", context="a"), context="b")
