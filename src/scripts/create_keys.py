"""Create the demo API keys and print each raw key once.

The server never stores the raw key. It stores SHA-256(pepper + key).
"""

from __future__ import annotations

from ..auth import hash_key
from ..config import get_settings


def main() -> None:
    settings = get_settings()
    print("Raw keys (shown once). Store them in a password manager, not in git.")
    for raw, team in settings.api_keys.items():
        digest = hash_key(raw, settings.key_pepper)
        print(f"team={team} key_id={digest[:12]} raw_key={raw}")
    print("Revoke a key with: python -m src.scripts.revoke_key <raw_key>")


if __name__ == "__main__":
    main()
