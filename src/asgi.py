"""ASGI entrypoint: ``uvicorn src.asgi:app``.

App creation lives here (not in ``src.api``) so importing ``src.api`` in tests
does not build the store/LLM as a side effect.
"""

from .api import create_app

app = create_app()
