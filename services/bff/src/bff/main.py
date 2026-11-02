"""ASGI entry point: `uvicorn bff.main:app`."""

from pbip_common.logging import configure_logging

from bff import __version__
from bff.app import build_app
from bff.settings import get_settings

configure_logging("bff", __version__, get_settings().log_level)
app = build_app()
