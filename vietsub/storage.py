"""Moved to ``vietsub.core.storage``; this name is an alias of that module for existing imports."""
import sys

from vietsub.core import storage as _implementation

sys.modules[__name__] = _implementation
