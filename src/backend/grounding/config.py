"""Grounding settings. Read on every call so tests can change them. This is the only module that reads the environment."""

import os

MODES = ("shadow", "enforce")
DEFAULT_MODE = "shadow"


def raw_mode() -> str:
    return os.environ.get("GROUNDING_MODE", DEFAULT_MODE).strip().lower()


def mode() -> str:
    """'shadow' (default): run the checks and log what they would do; change nothing for the user.
    'enforce': refuse or hold back answers the checks do not support. An unknown value means 'shadow'
    (and `mode_valid()` is False so it is visible in the audit log); there is no way to switch the checks off."""
    value = raw_mode()
    return value if value in MODES else DEFAULT_MODE


def mode_valid() -> bool:
    return raw_mode() in MODES
