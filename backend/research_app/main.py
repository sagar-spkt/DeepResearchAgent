"""ASGI entry point: `uvicorn research_app.main:app`.
"""

from .api import create_app

app = create_app()

__all__ = ["app"]
