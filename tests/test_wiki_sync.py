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


def _mock_response(data: dict, status: int = 200):
    mock = MagicMock()
    mock.status_code = status
    mock.json.return_value = data
    mock.raise_for_status = MagicMock()
    return mock


def test_wiki_client_get_page_found():
    from wiki_sync import WikiClient

    client = WikiClient("http://wikijs:3000", "test-key")
    page_data = {"data": {"pages": {"singleByPath": {"id": 42, "title": "Theron", "content": "# Theron"}}}}

    with patch("wiki_sync.requests.post", return_value=_mock_response(page_data)):
        page = client.get_page("npcs/theron")

    assert page is not None
    assert page["id"] == 42
    assert page["title"] == "Theron"


def test_wiki_client_get_page_not_found():
    from wiki_sync import WikiClient

    client = WikiClient("http://wikijs:3000", "test-key")
    page_data = {"data": {"pages": {"singleByPath": None}}}

    with patch("wiki_sync.requests.post", return_value=_mock_response(page_data)):
        page = client.get_page("npcs/nobody")

    assert page is None


def test_wiki_client_create_page_success():
    from wiki_sync import WikiClient

    client = WikiClient("http://wikijs:3000", "test-key")
    resp_data = {"data": {"pages": {"create": {"responseResult": {"succeeded": True, "errorCode": 0, "message": ""}}}}}

    with patch("wiki_sync.requests.post", return_value=_mock_response(resp_data)):
        ok = client.create_page("npcs/theron", "Theron", "# Theron\n\nA fighter.", ["npc"])

    assert ok is True


def test_wiki_client_update_page_success():
    from wiki_sync import WikiClient

    client = WikiClient("http://wikijs:3000", "test-key")
    resp_data = {"data": {"pages": {"update": {"responseResult": {"succeeded": True, "errorCode": 0, "message": ""}}}}}

    with patch("wiki_sync.requests.post", return_value=_mock_response(resp_data)):
        ok = client.update_page(42, "npcs/theron", "Theron", "# Theron\n\nUpdated.", ["npc"])

    assert ok is True


def test_render_new_page_npc_contains_key_sections():
    from wiki_sync import render_new_page

    entity = {
        "name": "Theron",
        "aliases": ["The Scarred One"],
        "role": "ally",
        "description": "A battle-hardened fighter with a scar across his left eye.",
        "quotes": ["I don't negotiate with the dead."],
        "session_notes": "Encountered at the Broken Barrel.",
    }
    page = render_new_page("npc", entity, "Stormhaven_2026-05-06.txt", "2026-05-06",
                           scrollkeeper_url="http://localhost:3000")

    assert "# Theron" in page
    assert "The Scarred One" in page
    assert "A battle-hardened fighter" in page
    assert "I don't negotiate with the dead." in page
    assert "2026-05-06" in page
    assert "Stormhaven_2026-05-06.txt" in page


def test_render_new_page_location_contains_key_sections():
    from wiki_sync import render_new_page

    entity = {
        "name": "Stormhaven",
        "parent": "The Ember Coast",
        "description": "A fog-shrouded port city of 30,000 souls.",
        "session_notes": "Party arrived by ship.",
    }
    page = render_new_page("location", entity, "session.txt", "2026-05-06",
                           scrollkeeper_url="http://localhost:3000")

    assert "# Stormhaven" in page
    assert "The Ember Coast" in page
    assert "fog-shrouded" in page


def test_render_session_update_block():
    from wiki_sync import render_session_update

    block = render_session_update(
        session_notes="Theron revealed he knows the Obsidian Hand.",
        session_filename="Stormhaven_2026-05-13.txt",
        session_date="2026-05-13",
        scrollkeeper_url="http://localhost:3000",
    )

    assert "2026-05-13" in block
    assert "Obsidian Hand" in block
    assert "Stormhaven_2026-05-13.txt" in block
    assert block.startswith("\n---")


def test_upsert_entity_creates_when_page_missing():
    from wiki_sync import WikiClient, upsert_entity

    client = MagicMock(spec=WikiClient)
    client.get_page.return_value = None
    client.create_page.return_value = True

    entity = {"name": "Theron", "aliases": [], "role": "ally",
              "description": "A fighter.", "quotes": [], "session_notes": "Met him."}
    upsert_entity(client, "npc", entity, "session.txt", "2026-05-06",
                  scrollkeeper_url="http://localhost:3000")

    client.get_page.assert_called_once_with("npcs/theron")
    client.create_page.assert_called_once()
    client.update_page.assert_not_called()


def test_upsert_entity_updates_when_page_exists():
    from wiki_sync import WikiClient, upsert_entity

    client = MagicMock(spec=WikiClient)
    client.get_page.return_value = {"id": 42, "title": "Theron", "content": "# Theron\n\nA fighter."}
    client.update_page.return_value = True

    entity = {"name": "Theron", "aliases": [], "role": "ally",
              "description": "A fighter.", "quotes": [], "session_notes": "Fought the dragon."}
    upsert_entity(client, "npc", entity, "session2.txt", "2026-05-13",
                  scrollkeeper_url="http://localhost:3000")

    client.get_page.assert_called_once_with("npcs/theron")
    client.create_page.assert_not_called()
    update_call = client.update_page.call_args
    assert "Fought the dragon" in update_call[0][3]  # content arg


def test_sync_session_calls_upsert_for_each_entity(tmp_path):
    from wiki_sync import sync_session

    transcript = tmp_path / "Stormhaven_2026-05-06.txt"
    transcript.write_text("[Theron 00:01:00]: We go north.")

    entities = {
        "npcs": [{"name": "Theron", "aliases": [], "role": "ally",
                  "description": "A fighter.", "quotes": [], "session_notes": "Led north."}],
        "locations": [{"name": "Stormhaven", "parent": None, "description": "A city.",
                       "session_notes": "Party departed."}],
        "items": [],
        "factions": [],
    }
    wiki_cfg = {"url": "http://wikijs:3000", "api_key": "key",
                "scrollkeeper_url": "http://localhost:3000"}

    with patch("wiki_sync.extract_entities", return_value=entities), \
         patch("wiki_sync.WikiClient") as MockClient:
        mock_client = MagicMock()
        mock_client.get_page.return_value = None
        mock_client.create_page.return_value = True
        MockClient.return_value = mock_client

        sync_session(transcript, wiki_cfg)

    assert mock_client.create_page.call_count == 2  # 1 NPC + 1 location
