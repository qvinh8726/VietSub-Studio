"""VietSub Studio v4.0 foundation: frozen contracts, interfaces and mocks.

Layout (see docs/V4_ARCHITECTURE.md and INTEGRATION_RULES.md):

- ``vietsub.v4.contracts``  FROZEN data contracts (project.vss.json, series_profile.json,
  style_preset.json, the event bus envelope and ``migrate_v3_to_v4``).
- ``vietsub.v4.interfaces`` FROZEN abstract base classes every agent implements or consumes.
- ``vietsub.v4.mocks``      FROZEN deterministic mocks and a standalone mock HTTP server so
  the UI and QC/MCP agents can work without waiting for the visual and audio agents.
- ``vietsub.v4.visual``     Owned by agent1-visual.
- ``vietsub.v4.audio``      Owned by agent2-audio.
- ``vietsub.v4.qc_mcp``     Owned by agent4-qc-mcp.

Nothing in this package imports Flask, the ``app`` module or the desktop layer, except the
mock server, which imports Flask on demand.
"""
from __future__ import annotations

V4_SCHEMA_VERSION = "4.0"

__all__ = ["V4_SCHEMA_VERSION"]
