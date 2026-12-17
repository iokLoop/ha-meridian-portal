"""Every translation has exactly the English keys and placeholders."""

import json
import re
from pathlib import Path

import pytest

FOLDER = Path(__file__).parent.parent / "custom_components" / "meridian_portal" / "translations"


def _flat(data, prefix=""):
    out = {}
    for key, value in data.items():
        if isinstance(value, dict):
            out |= _flat(value, f"{prefix}{key}.")
        else:
            out[prefix + key] = value
    return out


ENGLISH = _flat(json.loads((FOLDER / "en.json").read_text()))


@pytest.mark.parametrize("language", ["es"])
def test_translation_matches_english(language):
    other = _flat(json.loads((FOLDER / f"{language}.json").read_text()))
    assert other.keys() == ENGLISH.keys()
    for key, text in ENGLISH.items():
        assert set(re.findall(r"{\w+}", other[key])) == set(re.findall(r"{\w+}", text)), key
