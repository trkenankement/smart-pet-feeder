"""English and Turkish must have the same texts."""

import json
from pathlib import Path

FILES = Path(__file__).parents[1] / "custom_components/smart_pet_feeder/translations"


def keys(value, path=""):
    if not isinstance(value, dict):
        return {path}
    return {key for name, part in value.items() for key in keys(part, f"{path}/{name}")}


def test_same_keys():
    english, turkish = (json.loads((FILES / f"{x}.json").read_text("utf-8")) for x in ("en", "tr"))
    assert keys(english) == keys(turkish)


def test_entity_names_differ():
    """Two entities with one name cannot be told apart on the device page."""
    for language in ("en", "tr"):
        entities = json.loads((FILES / f"{language}.json").read_text("utf-8"))["entity"]
        names = [text["name"] for platform in entities.values() for text in platform.values()]
        assert len(names) == len(set(names)), language
