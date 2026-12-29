"""Build-pinned Ed25519 release trust configuration.

Production payloads replace these empty defaults with an independently approved public key.
The key is public; private signing material is never placed in an application payload.
"""

RELEASE_KEY_ID: str | None = None
RELEASE_PUBLIC_KEY_B64: str | None = None
