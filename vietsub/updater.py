"""Moved to ``vietsub.desktop.updater``; this name is an alias of that module for existing imports."""
import sys

from vietsub.desktop import updater as _implementation

sys.modules[__name__] = _implementation
