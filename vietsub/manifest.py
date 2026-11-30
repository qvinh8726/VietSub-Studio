"""Moved to ``vietsub.core.manifest``; this name is an alias of that module for existing imports."""
import sys

from vietsub.core import manifest as _implementation

sys.modules[__name__] = _implementation
