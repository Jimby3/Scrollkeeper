import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient


def make_transcript(tmp_path, name, lines):
    f = tmp_path / name
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f


def test_compute_stats_word_counts(tmp_path):
    from web import compute_stats
    f = make_transcript(tmp_path, "2026-01-01_session.txt", [
        "[Alice 10:00:00]: the dragon attacks",
        "[Bob 10:00:01]: I cast fireball",
    ])
    result = compute_stats([f])
    assert result["word_counts"]["dragon"]["total"] == 1
    assert result["word_counts"]["dragon"]["by_speaker"]["Alice"] == 1
    assert result["word_counts"]["fireball"]["total"] == 1
    assert result["word_counts"]["fireball"]["by_speaker"]["Bob"] == 1


def test_compute_stats_word_counts_by_session(tmp_path):
    from web import compute_stats
    f1 = make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: dragon dragon"])
    f2 = make_transcript(tmp_path, "2026-01-02_session.txt", ["[Bob 10:00:00]: dragon"])
    result = compute_stats([f1, f2])
    assert result["word_counts"]["dragon"]["by_session"]["2026-01-01_session.txt"] == 2
    assert result["word_counts"]["dragon"]["by_session"]["2026-01-02_session.txt"] == 1


def test_compute_stats_speakers(tmp_path):
    from web import compute_stats
    f = make_transcript(tmp_path, "2026-01-01_session.txt", [
        "[Alice 10:00:00]: hello world",
        "[Alice 10:00:01]: more words",
        "[Bob 10:00:02]: hi there",
    ])
    result = compute_stats([f])
    assert result["speakers"]["Alice"]["lines"] == 2
    assert result["speakers"]["Bob"]["lines"] == 1
    assert result["totals"]["lines"] == 3
    assert result["totals"]["speakers"] == 2


def test_compute_stats_no_word_cap(tmp_path):
    from web import compute_stats
    import itertools
    import string
    words = [''.join(p) for p in itertools.islice(itertools.product(string.ascii_lowercase, repeat=3), 200)]
    lines = [f"[Alice 10:00:00]: {w}" for w in words]
    f = make_transcript(tmp_path, "2026-01-01_session.txt", lines)
    result = compute_stats([f])
    assert len(result["word_counts"]) == 200


def test_compute_stats_skips_unreadable(tmp_path):
    from web import compute_stats
    missing = tmp_path / "ghost_session.txt"
    result = compute_stats([missing])
    assert result["totals"]["lines"] == 0


def test_compute_stats_multiple_sessions(tmp_path):
    from web import compute_stats
    f1 = make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: sword"])
    f2 = make_transcript(tmp_path, "2026-01-02_session.txt", ["[Alice 10:00:00]: sword"])
    result = compute_stats([f1, f2])
    assert result["word_counts"]["sword"]["total"] == 2
    assert result["speakers"]["Alice"]["sessions"] == 2


def test_build_context_single_session(tmp_path):
    from web import build_context
    f = make_transcript(tmp_path, "2026-01-01_session.txt", [
        "[Alice 10:00:00]: hello world",
    ])
    result = build_context("2026-01-01_session.txt", transcripts_dir=tmp_path)
    assert "hello world" in result
    assert "2026-01-01_session.txt" in result


def test_build_context_all(tmp_path):
    from web import build_context
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: first"])
    make_transcript(tmp_path, "2026-01-02_session.txt", ["[Bob 10:00:00]: second"])
    result = build_context("all", transcripts_dir=tmp_path)
    assert "first" in result
    assert "second" in result


def test_build_context_truncation(tmp_path):
    from web import build_context
    # Two sessions, tight max_chars so only one fits
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: " + "x" * 400])
    make_transcript(tmp_path, "2026-01-02_session.txt", ["[Bob 10:00:00]: " + "y" * 400])
    result = build_context("all", transcripts_dir=tmp_path, max_chars=500)
    assert "omitted due to length" in result


def test_build_context_missing_file(tmp_path):
    from web import build_context
    result = build_context("ghost_session.txt", transcripts_dir=tmp_path)
    assert result == ""


def test_stats_route_returns_200(tmp_path, monkeypatch):
    import web as web_module
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", [
        "[Alice 10:00:00]: dragon strikes",
        "[Bob 10:00:01]: I dodge",
    ])
    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.get("/stats")
    assert resp.status_code == 200
    assert "dragon" in resp.text


def test_stats_route_includes_session_titles_json(tmp_path, monkeypatch):
    import web as web_module
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "S05_2026-01-01_session.txt", ["[Alice 10:00:00]: dragon"])
    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.get("/stats")
    assert resp.status_code == 200
    assert '"S05_2026-01-01_session.txt": "Session 5"' in resp.text


def test_stats_route_scoped_to_session(tmp_path, monkeypatch):
    import web as web_module
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: griffon"])
    make_transcript(tmp_path, "2026-01-02_session.txt", ["[Bob 10:00:00]: kraken"])

    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.get("/stats", params={"session": "2026-01-01_session.txt"})
    assert resp.status_code == 200
    assert "griffon" in resp.text
    assert "kraken" not in resp.text


def test_stats_route_invalid_session_falls_back_to_all(tmp_path, monkeypatch):
    import web as web_module
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: griffon"])

    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.get("/stats", params={"session": "../../etc/passwd"})
    assert resp.status_code == 200
    assert "griffon" in resp.text


def test_ask_route_returns_answer(tmp_path, monkeypatch):
    import web as web_module
    import subprocess
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: the dragon attacks"])

    fake_result = subprocess.CompletedProcess([], 0, stdout="Alice talked about a dragon.", stderr="")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: fake_result)

    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.post("/ask", data={"question": "Who spoke?", "scope": "all"})
    assert resp.status_code == 200
    assert "dragon" in resp.text


def test_ask_route_missing_claude(tmp_path, monkeypatch):
    import web as web_module
    import subprocess
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: hello"])
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError()))

    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.post("/ask", data={"question": "test", "scope": "all"})
    assert resp.status_code == 200
    assert "not available" in resp.text


def test_ask_route_empty_question(tmp_path, monkeypatch):
    import web as web_module
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.post("/ask", data={"question": "", "scope": "all"})
    assert resp.status_code == 200
    assert "enter a question" in resp.text.lower()


def test_session_route_links_to_scoped_stats(tmp_path, monkeypatch):
    import web as web_module
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: griffon"])

    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.get("/session/2026-01-01_session.txt")
    assert resp.status_code == 200
    assert "/stats?session=2026-01-01_session.txt" in resp.text
