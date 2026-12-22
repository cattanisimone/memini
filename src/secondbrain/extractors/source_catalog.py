"""Compatibility imports for launchers using the original extractor catalog."""
from ..connectors.catalog import (
    EXTRA, LIMITS, PROFILES, SCOPES, SECTIONS, Profile, catalog, example, name_ok, require, strings, validate,
)
from ..connectors.cli import arguments, describe, dispatch, manage
