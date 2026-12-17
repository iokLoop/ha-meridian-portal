"""Constants and manifest."""

import json
from pathlib import Path

from custom_components.meridian_portal.const import DOMAIN, KNOWN_PORTALS

ROOT = Path(__file__).parents[1] / "custom_components" / "meridian_portal"


def test_known_portals():
    assert KNOWN_PORTALS["owen_electric"] == ("Owen Electric Cooperative", "https://billing.owenelectric.com", "America/New_York")
    assert KNOWN_PORTALS["york_electric"] == ("York Electric Cooperative", "https://www2.yorkelectric.net", "America/New_York")


def test_manifest():
    manifest = json.loads((ROOT / "manifest.json").read_text())
    assert manifest["domain"] == DOMAIN == "meridian_portal"
    assert manifest["config_flow"] is True
    assert manifest["iot_class"] == "cloud_polling"
    assert "beautifulsoup4>=4.14.3,<5" in manifest["requirements"]
    assert manifest["dependencies"] == ["recorder"]
