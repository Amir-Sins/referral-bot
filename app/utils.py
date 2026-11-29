"""Small shared helpers."""
from __future__ import annotations

import secrets


def make_ref_code() -> str:
    """A short, unguessable token used in the deep link."""
    return secrets.token_urlsafe(9)
