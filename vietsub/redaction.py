"""Moved to ``vietsub.core.redaction``; this name is an alias of that module for existing imports."""
import sys

from vietsub.core import redaction as _implementation

sys.modules[__name__] = _implementation
