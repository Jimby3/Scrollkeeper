# tests/test_wiki_sync.py
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent.parent))


def test_parse_json_from_output_clean():
    from wiki_sync import parse_json_from_output

    raw = '{"npcs": [], "locations": [], "items": [], "factions": []}'
    result = parse_json_from_output(raw)
    assert result == {"npcs": [], "locations": [], "items": [], "factions": []}


def test_parse_json_from_output_with_preamble():
    from wiki_sync import parse_json_from_output

    raw = 'Here is the extracted JSON:\n\n{"npcs": [{"name": "Theron"}], "locations": [], "items": [], "factions": []}'
    result = parse_json_from_output(raw)
    assert result["npcs"][0]["name"] == "Theron"


def test_parse_json_from_output_invalid_returns_empty():
    from wiki_sync import parse_json_from_output

    result = parse_json_from_output("not json at all")
    assert result == {"npcs": [], "locations": [], "items": [], "factions": []}
