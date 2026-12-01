import os

from starlette.types import ASGIApp

from llm_api.app import create_app
from llm_api.request_log import configure_logging
from llm_api.settings import Settings, SettingsError, load_settings


def create() -> ASGIApp:
    try:
        settings: Settings = load_settings(os.environ)
    except SettingsError as error:
        raise SystemExit(f"error: {error}") from None
    configure_logging()
    return create_app(settings)
