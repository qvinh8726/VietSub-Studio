"""Moved to ``vietsub.core.srt_utils``; this name is an alias of that module for existing imports."""
import sys

from vietsub.core import srt_utils as _implementation

sys.modules[__name__] = _implementation
