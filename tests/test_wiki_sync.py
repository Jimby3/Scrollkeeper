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


def test_extract_entities_returns_parsed_json(tmp_path):
    from wiki_sync import extract_entities

    transcript = tmp_path / "session.txt"
    transcript.write_text("[Theron 00:01:00]: I don't negotiate with the dead.")

    claude_output = json.dumps({
        "npcs": [{"name": "Theron", "aliases": [], "role": "ally",
                  "description": "A scarred fighter.", "quotes": ["I don't negotiate with the dead."],
                  "session_notes": "Introduced at the Broken Barrel."}],
        "locations": [], "items": [], "factions": [],
    })

    with patch("wiki_sync.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout=claude_output, stderr="")
        result = extract_entities(transcript)

    assert len(result["npcs"]) == 1
    assert result["npcs"][0]["name"] == "Theron"
    mock_run.assert_called_once()
    call_args = mock_run.call_args
    assert "claude" in call_args[0][0]


def test_extract_entities_returns_empty_on_claude_failure(tmp_path):
    from wiki_sync import extract_entities

    transcript = tmp_path / "session.txt"
    transcript.write_text("Some transcript.")

    with patch("wiki_sync.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="error")
        result = extract_entities(transcript)

    assert result == {"npcs": [], "locations": [], "items": [], "factions": []}
