"""Configuración del despliegue: se lee del entorno, se valida y falla pronto.

Cada dato admite ``KRONIAM_X`` o ``KRONIAM_X_FILE``, nunca ambos. Los mensajes de
error nombran la variable y no repiten su valor, que puede contener secretos.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from ipaddress import IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

from core import smtp
from core.hosts import HOSTNAME

type Network = IPv4Network | IPv6Network

LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
DEFAULT_PORTS = {"http": 80, "https": 443}
POSTGRES_OPTIONS = {"sslmode", "sslrootcert", "sslcert", "sslkey", "connect_timeout"}


class ConfigurationError(ImproperlyConfigured):
    """Configuración inválida; reúne todos los problemas encontrados."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("Configuración no válida:\n" + "\n".join(f"- {p}" for p in problems))


class Profile(StrEnum):
    LOCAL = "local"
    PRODUCTION = "production"


@dataclass(frozen=True)
class Config:
    profile: Profile
    data_dir: Path
    public_url: str | None
    allowed_hosts: tuple[str, ...]
    trusted_proxies: tuple[Network, ...]
    log_level: str
    port: int
    auto_migrate: bool
    audit_retention_days: int
    database: dict[str, Any] = field(repr=False)
    master_key: str | None = field(repr=False)
    secret_key: str | None = field(repr=False)
    setup_code: str | None = field(repr=False)
    # Para otros contenedores (ADR-16). Solo atiende lo que va de servidor a servidor.
    internal_url: str | None = None
    internal_host: str | None = None
    # Lo que el despliegue fija del correo: manda sobre la consola.
    smtp: Mapping[str, str] = field(default_factory=dict, repr=False)
    # Proveedores OpenID Connect de una red privada, por nombre. Los demás deben ser públicos.
    private_providers: tuple[str, ...] = ()


def _read(env: Mapping[str, str], name: str) -> str | None:
    """Valor de ``name`` o de su archivo. Una variable vacía equivale a no definida."""
    value, file = env.get(name), env.get(f"{name}_FILE")
    if value and file:
        raise ValueError(f"{name} y {name}_FILE están definidas a la vez; deja solo una.")
    if not file:
        return value or None
    try:
        content = Path(file).read_text(encoding="utf-8").rstrip("\r\n")
    except OSError, UnicodeDecodeError:
        raise ValueError(f"{name}_FILE apunta a un archivo que no se puede leer.") from None
    if not content:
        raise ValueError(f"{name}_FILE apunta a un archivo vacío.")
    return content


def _profile(value: str | None) -> Profile:
    try:
        return Profile(value or Profile.LOCAL)
    except ValueError:
        raise ValueError("KRONIAM_PROFILE debe ser 'local' o 'production'.") from None


def _log_level(value: str | None) -> str:
    level = (value or "INFO").upper()
    if level not in LOG_LEVELS:
        raise ValueError(f"KRONIAM_LOG_LEVEL debe ser uno de: {', '.join(LOG_LEVELS)}.")
    return level


def _port(value: str | None) -> int:
    if value is None:
        return 8000
    if not (value.isascii() and value.isdigit() and 0 < int(value) < 65536):
        raise ValueError("KRONIAM_PORT debe ser un número entre 1 y 65535.")
    return int(value)


def _auto_migrate(value: str | None) -> bool:
    if value not in {None, "true", "false"}:
        raise ValueError("KRONIAM_AUTO_MIGRATE debe ser 'true' o 'false'.")
    return value != "false"


def _retention(value: str | None) -> int:
    if value is None:
        return 365
    if not (value.isascii() and value.isdigit() and 30 <= int(value) <= 36500):
        raise ValueError("KRONIAM_AUDIT_RETENTION_DAYS debe ser un número entre 30 y 36500.")
    return int(value)


def _host(hostname: str) -> str:
    """Host en la forma que exige ``ALLOWED_HOSTS``; rechaza comodines."""
    if ":" in hostname:
        return f"[{IPv6Address(hostname)}]"
    if not HOSTNAME.fullmatch(hostname):
        raise ValueError
    return hostname


def parse_public_url(value: str | None) -> tuple[str | None, str | None]:
    """URL pública sin barra final ni puerto por defecto, y su host."""
    if value is None:
        return None, None
    try:
        parts = urlsplit(value)
        host, port = _host(parts.hostname or ""), parts.port
    except ValueError:
        raise ValueError("KRONIAM_PUBLIC_URL no contiene un host válido.") from None
    if parts.scheme not in DEFAULT_PORTS:
        raise ValueError("KRONIAM_PUBLIC_URL debe empezar por https:// o http://.")
    if "@" in parts.netloc or parts.path not in {"", "/"} or "?" in value or "#" in value:
        raise ValueError(
            "KRONIAM_PUBLIC_URL solo admite esquema, host y puerto, "
            "por ejemplo https://id.example.org."
        )
    if parts.scheme == "http" and host not in LOCAL_HOSTS:
        raise ValueError("KRONIAM_PUBLIC_URL debe usar https:// salvo en localhost.")
    suffix = "" if port in {None, DEFAULT_PORTS[parts.scheme]} else f":{port}"
    return f"{parts.scheme}://{host}{suffix}", host


def parse_internal_url(value: str | None) -> tuple[str | None, str | None]:
    """Como la pública, pero admite ``http://`` con cualquier nombre: es una red privada."""
    if value is None:
        return None, None
    try:
        parts = urlsplit(value)
        host, port = _host(parts.hostname or ""), parts.port
    except ValueError:
        raise ValueError("KRONIAM_INTERNAL_URL no contiene un host válido.") from None
    if parts.scheme not in DEFAULT_PORTS:
        raise ValueError("KRONIAM_INTERNAL_URL debe empezar por http:// o https://.")
    if "@" in parts.netloc or parts.path not in {"", "/"} or "?" in value or "#" in value:
        raise ValueError(
            "KRONIAM_INTERNAL_URL solo admite esquema, host y puerto, "
            "por ejemplo http://kroniam:8000."
        )
    suffix = "" if port in {None, DEFAULT_PORTS[parts.scheme]} else f":{port}"
    return f"{parts.scheme}://{host}{suffix}", host


def _trusted_proxies(value: str | None) -> tuple[Network, ...]:
    networks: list[Network] = []
    for item in filter(None, (part.strip() for part in (value or "").split(","))):
        try:
            network = ip_network(item)
        except ValueError:
            raise ValueError(
                "KRONIAM_TRUSTED_PROXIES debe ser una lista de IP o redes CIDR separadas por comas."
            ) from None
        if network.prefixlen == 0:
            raise ValueError("KRONIAM_TRUSTED_PROXIES no puede abarcar todas las direcciones.")
        networks.append(network)
    return tuple(networks)


def _private_providers(value: str | None) -> tuple[str, ...]:
    names = tuple(filter(None, (part.strip().lower() for part in (value or "").split(","))))
    if not all(HOSTNAME.fullmatch(name) for name in names):
        raise ValueError(
            "KRONIAM_PRIVATE_PROVIDERS debe ser una lista de nombres separados por comas, "
            "sin https:// ni puerto."
        )
    return names


def _database(value: str | None, data_dir: Path) -> dict[str, Any]:
    if value is None:
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": data_dir / "kroniam.sqlite3",
            "OPTIONS": {
                "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
                "transaction_mode": "IMMEDIATE",
                # Segundos de espera si otro proceso está escribiendo.
                "timeout": 20,
            },
        }
    invalid = ValueError(
        "KRONIAM_DATABASE_URL debe tener la forma postgresql://usuario:clave@host:puerto/base."
    )
    try:
        parts = urlsplit(value)
        host, port = parts.hostname, parts.port
        query = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=bool(parts.query))
    except ValueError:
        raise invalid from None
    name = unquote(parts.path.removeprefix("/"))
    if parts.scheme not in {"postgresql", "postgres"} or not host or not name or parts.fragment:
        raise invalid
    options = dict(query)
    if not options.keys() <= POSTGRES_OPTIONS:
        raise ValueError(
            f"KRONIAM_DATABASE_URL solo admite las opciones: {', '.join(sorted(POSTGRES_OPTIONS))}."
        )
    return {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": host,
        "PORT": port or 5432,
        "NAME": name,
        "USER": unquote(parts.username or ""),
        "PASSWORD": unquote(parts.password or ""),
        "OPTIONS": {"connect_timeout": "5", **options},
    }


def _smtp(env: Mapping[str, str], problems: list[str]) -> dict[str, str]:
    """Con servidor, toda la conexión es del despliegue: la consola no puede enviar su
    contraseña a otro sitio ni quitarle el cifrado. El remitente se puede fijar solo.
    """
    found: dict[str, str] = {}
    wrong = len(problems)
    for name, clean in smtp.FIELDS.items():
        variable = f"KRONIAM_SMTP_{name.upper()}"
        try:
            value = _read(env, variable)
        except ValueError as error:
            problems.append(str(error))
            continue
        if value is not None:
            try:
                found[name] = clean(value)
            except ValueError as error:
                problems.append(f"{variable} {error}.")
    if len(problems) > wrong:
        return {}
    if "host" not in found:
        if found.keys() - {"sender"}:
            problems.append("Las variables KRONIAM_SMTP_* de conexión exigen KRONIAM_SMTP_HOST.")
        return found
    security = found.setdefault("security", "starttls")
    found = {"port": smtp.PORTS[security], "username": "", "password": ""} | found
    problems.extend(
        f"KRONIAM_SMTP_{name.upper()}: {text}." for name, text in smtp.problems(found).items()
    )
    return found


def load(env: Mapping[str, str]) -> Config:
    """Valida todo el entorno y, si algo falla, informa de todos los problemas juntos."""
    problems: list[str] = []

    def get[T](name: str, parse: Any, default: T) -> T:
        try:
            result: T = parse(_read(env, name))
        except ValueError as error:
            problems.append(str(error))
            return default
        return result

    profile = get("KRONIAM_PROFILE", _profile, Profile.LOCAL)
    data_dir = get("KRONIAM_DATA_DIR", lambda v: Path(v or "/data"), Path("/data"))
    found = len(problems)
    public_url, host = get("KRONIAM_PUBLIC_URL", parse_public_url, (None, None))
    url_is_valid = len(problems) == found
    internal_url, internal_host = get("KRONIAM_INTERNAL_URL", parse_internal_url, (None, None))
    proxies = get("KRONIAM_TRUSTED_PROXIES", _trusted_proxies, ())
    log_level = get("KRONIAM_LOG_LEVEL", _log_level, "INFO")
    port = get("KRONIAM_PORT", _port, 8000)
    auto_migrate = get("KRONIAM_AUTO_MIGRATE", _auto_migrate, True)
    retention = get("KRONIAM_AUDIT_RETENTION_DAYS", _retention, 365)
    found = len(problems)
    database = get("KRONIAM_DATABASE_URL", lambda v: _database(v, data_dir), dict[str, Any]())
    database_is_valid = len(problems) == found
    master_key = get("KRONIAM_MASTER_KEY", lambda v: v, None)
    secret_key = get("KRONIAM_SECRET_KEY", lambda v: v, None)
    setup_code = get("KRONIAM_SETUP_CODE", lambda v: v, None)
    private_providers = get("KRONIAM_PRIVATE_PROVIDERS", _private_providers, ())
    mail = _smtp(env, problems)

    if profile is Profile.PRODUCTION:
        if url_is_valid and not (public_url or "").startswith("https://"):
            problems.append("El perfil production exige KRONIAM_PUBLIC_URL con https://.")
        if database_is_valid and not database["ENGINE"].endswith("postgresql"):
            problems.append("El perfil production exige PostgreSQL en KRONIAM_DATABASE_URL.")
    public_hosts = LOCAL_HOSTS if host is None or host in LOCAL_HOSTS else (host,)
    if internal_host is not None and internal_host in public_hosts:
        # Por el host se distingue qué dirección se usa: tienen que ser distintos.
        problems.append("KRONIAM_INTERNAL_URL debe usar un nombre distinto del público.")
    if problems:
        raise ConfigurationError(problems)

    allowed_hosts = public_hosts + ((internal_host,) if internal_host else ())
    return Config(
        profile=profile,
        data_dir=data_dir,
        public_url=public_url,
        allowed_hosts=allowed_hosts,
        trusted_proxies=proxies,
        log_level=log_level,
        port=port,
        auto_migrate=auto_migrate,
        audit_retention_days=retention,
        database=database,
        master_key=master_key,
        secret_key=secret_key,
        setup_code=setup_code,
        internal_url=internal_url,
        internal_host=internal_host,
        smtp=mail,
        private_providers=private_providers,
    )


def is_trusted(address: str, networks: tuple[Network, ...]) -> bool:
    """Indica si ``address`` pertenece a un proxy declarado."""
    try:
        ip = ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in network for network in networks)
