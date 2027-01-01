"""MCP stdio bridge tests: protocol surface and tool behaviour (no network)."""

import json

import mcp_server


def _rpc(method, params=None, msg_id=1):
    msg = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        msg["params"] = params
    if msg_id is not None:
        msg["id"] = msg_id
    return msg


def test_initialize_echoes_protocol_and_advertises_tools():
    out = mcp_server._handle(_rpc("initialize", {"protocolVersion": "2025-06-18"}))
    assert out["result"]["protocolVersion"] == "2025-06-18"
    assert "tools" in out["result"]["capabilities"]
    assert out["result"]["serverInfo"]["name"] == "piSynapse-data"


def test_initialize_defaults_protocol():
    out = mcp_server._handle(_rpc("initialize", {}))
    assert out["result"]["protocolVersion"] == mcp_server.PROTOCOL_VERSION


def test_initialized_notification_gets_no_reply():
    assert mcp_server._handle(_rpc("notifications/initialized", msg_id=None)) is None


def test_ping():
    assert mcp_server._handle(_rpc("ping"))["result"] == {}


def test_tools_list_shape():
    tools = mcp_server._handle(_rpc("tools/list"))["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == {"agenda", "search_notes", "get_note", "list_tasks", "free_busy",
                     "create_note", "create_task", "complete_task", "create_event"}
    for tool in tools:
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"


def test_unknown_method_is_an_error():
    out = mcp_server._handle(_rpc("resources/list"))
    assert out["error"]["code"] == -32601


def test_unknown_tool_is_an_error_result():
    out = mcp_server._handle(_rpc("tools/call", {"name": "nope", "arguments": {}}))
    assert out["result"]["isError"] is True
    assert "Unknown tool" in out["result"]["content"][0]["text"]


def test_agenda_merges_events_and_open_tasks(monkeypatch):
    def fake_api(path, params=None):
        if path == "/stores/events":
            return [{"summary": "Ders", "start_time": "2026-12-22 09:00",
                     "end_time": "2026-12-22 10:00", "location": "Kampüs"}]
        if path == "/stores/tasks":
            return [{"summary": "Rapor yaz", "due": "2026-12-23", "completed": False},
                    {"summary": "Bitti", "completed": True}]
        raise AssertionError(path)

    monkeypatch.setattr(mcp_server, "_api", fake_api)
    text = mcp_server._call_tool("agenda", {"days": 1})["content"][0]["text"]
    assert "Ders" in text and "Kampüs" in text
    assert "Rapor yaz" in text
    assert "Bitti" not in text


def test_search_notes_frames_results_as_untrusted(monkeypatch):
    monkeypatch.setattr(mcp_server, "_api", lambda path, params=None: [
        {"id": 1, "title": "Alışveriş", "content": "süt ve ekmek", "category": ""},
        {"id": 2, "title": "Başka", "content": "alakasız", "category": ""},
    ])
    text = mcp_server._call_tool("search_notes", {"query": "süt"})["content"][0]["text"]
    assert "id=1" in text and "Alışveriş" in text
    assert "id=2" not in text
    assert text.startswith("<untrusted-data>")


def test_search_notes_no_match(monkeypatch):
    monkeypatch.setattr(mcp_server, "_api", lambda path, params=None: [])
    text = mcp_server._call_tool("search_notes", {"query": "yok"})["content"][0]["text"]
    assert "No notes matched" in text


def test_get_note_found_and_missing(monkeypatch):
    monkeypatch.setattr(mcp_server, "_api", lambda path, params=None: [
        {"id": 7, "title": "Tasarım", "content": "metin", "category": "iş",
         "updated_at": "2026-12-21"}])
    ok = mcp_server._call_tool("get_note", {"note_id": 7})
    assert ok["isError"] is False and "Tasarım" in ok["content"][0]["text"]
    missing = mcp_server._call_tool("get_note", {"note_id": 8})
    assert missing["isError"] is True and "not found" in missing["content"][0]["text"]


def test_free_busy_rejects_bad_range(monkeypatch):
    monkeypatch.setattr(mcp_server, "_api", lambda path, params=None: [])
    out = mcp_server._call_tool("free_busy", {"start": "2026-12-22", "end": "2026-12-21"})
    assert out["isError"] is True and "end must be after start" in out["content"][0]["text"]


def test_free_busy_lists_slots(monkeypatch):
    seen = {}

    def fake_api(path, params=None):
        seen.update(params or {})
        return [{"summary": "Toplantı", "start_time": "2026-12-22 10:00",
                 "end_time": "2026-12-22 11:00"}]

    monkeypatch.setattr(mcp_server, "_api", fake_api)
    text = mcp_server._call_tool("free_busy", {"start": "2026-12-22", "end": "2026-12-23"})["content"][0]["text"]
    assert "Toplantı" in text
    assert seen["start"].startswith("2026-12-22") and seen["end"].startswith("2026-12-23")


def test_http_error_becomes_tool_error(monkeypatch):
    import urllib.error

    def boom(path, params=None):
        raise urllib.error.HTTPError(path, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(mcp_server, "_api", boom)
    out = mcp_server._call_tool("list_tasks", {})
    assert out["isError"] is True and "401" in out["content"][0]["text"]


def test_connection_error_is_reported(monkeypatch):
    import urllib.error

    def down(path, params=None):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(mcp_server, "_api", down)
    out = mcp_server._call_tool("list_tasks", {})
    assert out["isError"] is True and "Cannot reach piSynapse" in out["content"][0]["text"]


def test_main_loop_answers_jsonrpc_lines(monkeypatch, capsys):
    lines = "\n".join([
        json.dumps(_rpc("initialize", {"protocolVersion": "2024-11-05"}, msg_id=1)),
        json.dumps(_rpc("notifications/initialized", msg_id=None)),
        json.dumps(_rpc("tools/list", msg_id=2)),
    ]) + "\n"
    monkeypatch.setattr(mcp_server.sys, "stdin", __import__("io").StringIO(lines))
    assert mcp_server.main() == 0
    out = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [m["id"] for m in out] == [1, 2]


def test_stdio_write_tools_call_rest(monkeypatch):
    calls = []

    def fake_send(method, path, body):
        calls.append((method, path, body))
        if path == "/stores/notes":
            return {"id": 12, "title": body["title"]}
        if path == "/stores/tasks":
            return {"uid": "abc123", "summary": body["summary"], "due": body.get("due", "")}
        if path.startswith("/stores/tasks/"):
            return {"uid": "abc123", "summary": "Süt al", "completed": True}
        if path == "/stores/events":
            return {"uid": "evt1", **body}
        raise AssertionError((method, path))

    monkeypatch.setattr(mcp_server, "_api_send", fake_send)
    text = mcp_server._call_tool("create_note", {"title": "Not", "content": "içerik"})["content"][0]["text"]
    assert "Created note id=12" in text
    text = mcp_server._call_tool("create_task", {"summary": "Süt al", "due": "2027-01-05"})["content"][0]["text"]
    assert "Created task uid=abc123" in text and "2027-01-05" in text
    text = mcp_server._call_tool("complete_task", {"uid": "abc123"})["content"][0]["text"]
    assert "Task completed" in text and "Süt al" in text
    text = mcp_server._call_tool("create_event", {"summary": "Dişçi", "start_time": "2027-01-06 10:00"})["content"][0]["text"]
    assert "Created event uid=evt1" in text
    assert calls[0] == ("POST", "/stores/notes", {"title": "Not", "content": "içerik", "category": ""})
    assert calls[2] == ("PATCH", "/stores/tasks/abc123", {"completed": True})
    # Event payload is normalised: default end is +1h, times use the stores format.
    ev = calls[3][2]
    assert ev["start_time"] == "2027-01-06T10:00" and ev["end_time"] == "2027-01-06T11:00"


def test_event_payload_validation_and_all_day():
    ev = mcp_server.event_payload({"summary": "Tatil", "start_time": "2027-01-10", "all_day": True})
    assert ev["all_day"] is True and ev["start_time"] == "2027-01-10" and ev["end_time"] == "2027-01-11"
    import pytest

    with pytest.raises(ValueError):
        mcp_server.event_payload({"summary": "x", "start_time": "2027-01-10",
                                  "end_time": "2027-01-09"})
    with pytest.raises(ValueError):
        mcp_server.event_payload({"summary": "x", "start_time": "2027-01-10",
                                  "rrule": "FREQ=DAILY;\\nEVIL"})
    with pytest.raises(ValueError):
        mcp_server.event_payload({"summary": "x"})
