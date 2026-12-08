"""Revoke one API key. The raw key is not written to disk."""

from __future__ import annotations

import sys

from ..auth import KeyStore
from ..config import get_settings


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m src.scripts.revoke_key <raw_key>")
    store = KeyStore(get_settings())
    store.revoke(sys.argv[1])
    print("Key revoked. Further calls with it return 401.")


if __name__ == "__main__":
    main()
