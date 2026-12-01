import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from ipaddress import IPv6Address
from pathlib import Path


@dataclass(frozen=True)
class DatabaseSettings:
    host: str = "127.0.0.1"
    port: int = 3306
    user: str = "htzshop_reader"
    password: str = field(default="", repr=False)


def load_settings(environ: Mapping[str, str] = os.environ) -> DatabaseSettings:
    host: str = environ.get("DB_HOST", "127.0.0.1")
    if ":" in host:
        try:
            IPv6Address(host)
        except ValueError:
            raise ValueError("DB_HOST") from None
    elif not re.fullmatch(
        r"[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,251}[A-Za-z0-9])?\.?", host
    ):
        raise ValueError("DB_HOST")

    port_text: str = environ.get("DB_PORT", "3306")
    if not re.fullmatch(r"[0-9]{1,5}", port_text):
        raise ValueError("DB_PORT")
    port: int = int(port_text)
    if not 1 <= port <= 65535:
        raise ValueError("DB_PORT")

    user: str = environ.get("DB_USER", "htzshop_reader")
    if not user or len(user) > 128 or not user.isprintable() or user != user.strip():
        raise ValueError("DB_USER")

    password: str = environ.get("DB_PASSWORD", "")
    if "DB_PASSWORD" in environ:
        if password and not password.isprintable():
            raise ValueError("DB_PASSWORD")
    elif "DB_PASSWORD_FILE" in environ:
        try:
            with Path(environ["DB_PASSWORD_FILE"]).open(encoding="utf-8") as stream:
                password = stream.read(4097).removesuffix("\n")
            if not 1 <= len(password) <= 4096 or not password.isprintable():
                raise ValueError
        except (OSError, ValueError):
            raise ValueError("DB_PASSWORD_FILE") from None

    return DatabaseSettings(host, port, user, password)
