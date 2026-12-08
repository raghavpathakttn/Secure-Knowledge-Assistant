"""API-key authentication.

Raw keys exist only in the request and in the operator's env file. The
server compares SHA-256(pepper + key) digests with hmac.compare_digest.
A missing, unknown, or revoked key all resolve to None.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

from .config import Settings


def hash_key(raw_key: str, pepper: str) -> str:
    return hashlib.sha256(f"{pepper}:{raw_key}".encode("utf-8")).hexdigest()


class KeyStore:
    def __init__(self, settings: Settings):
        self._pepper = settings.key_pepper
        self._revoked_path = Path(settings.revoked_keys_path)
        self._by_hash = {
            hash_key(raw, self._pepper): team for raw, team in settings.api_keys.items()
        }
        self._revoked = self._load_revoked()

    def _load_revoked(self) -> set[str]:
        if not self._revoked_path.exists():
            return set()
        payload = json.loads(self._revoked_path.read_text(encoding="utf-8"))
        return set(payload.get("hashes", []))

    def resolve(self, raw_key: str | None) -> str | None:
        """Return the team, or None for missing, unknown, and revoked keys."""
        if not raw_key:
            return None
        digest = hash_key(raw_key, self._pepper)
        team: str | None = None
        # Always walk every stored digest so valid and invalid keys take a
        # similar amount of time.
        for stored, stored_team in self._by_hash.items():
            if hmac.compare_digest(stored, digest):
                team = stored_team
        if team is None:
            return None
        for revoked in self._revoked:
            if hmac.compare_digest(revoked, digest):
                return None
        return team

    def revoke(self, raw_key: str) -> None:
        digest = hash_key(raw_key, self._pepper)
        self._revoked.add(digest)
        self._revoked_path.parent.mkdir(parents=True, exist_ok=True)
        self._revoked_path.write_text(
            json.dumps({"hashes": sorted(self._revoked)}, indent=2),
            encoding="utf-8",
        )


def resolve_team(api_key: str | None, settings: Settings) -> str | None:
    return KeyStore(settings).resolve(api_key)
