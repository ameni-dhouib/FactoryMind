"""Tests run offline. The Claude path is tested against a tiny fake HTTP server that
imitates the Messages API, so no API key or network is needed."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from factorykg.assistant import Assistant
from factorykg.build_graph import load_graph
from factorykg.evaluate import same_answer
from factorykg.sparql import QueryResult, UnsafeQueryError, check, run


@pytest.fixture(scope="module")
def graph():
    return load_graph()


def test_graph_has_expected_shape(graph):
    pumps = run(graph, "SELECT ?t WHERE { ?m a sf:Pump ; sf:tag ?t }")
    assert len(pumps.rows) == 5
    sensors = run(graph, "SELECT (COUNT(?s) AS ?n) WHERE { ?s a sosa:Sensor }")
    assert sensors.rows[0][0] == 40          # 5 pumps x 8 sensors
    alerts = run(graph, "SELECT (COUNT(?a) AS ?n) WHERE { ?a a sf:AlertEpisode }")
    assert alerts.rows[0][0] > 0


@pytest.mark.parametrize("bad", [
    "INSERT DATA { sf:x sf:y sf:z }",
    "DELETE WHERE { ?s ?p ?o }",
    "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }",
    "SELECT * WHERE { SERVICE <http://evil.example/sparql> { ?s ?p ?o } }",
])
def test_unsafe_queries_are_rejected(bad):
    with pytest.raises((UnsafeQueryError, SyntaxError)):
        check(bad)


def test_syntax_error_is_reported():
    with pytest.raises(SyntaxError):
        check("SELECT ?x WHERE { ?x ")


def test_row_cap(graph):
    res = run(graph, "SELECT ?s ?p ?o WHERE { ?s ?p ?o }", max_rows=10)
    assert len(res.rows) == 10 and res.truncated


def test_same_answer_allows_extra_columns_but_not_wrong_values():
    gold = QueryResult(["tag"], [("P-101",)])
    assert same_answer(gold, QueryResult(["tag", "n"], [("P-101", 31)]))
    assert not same_answer(gold, QueryResult(["tag"], [("P-102",)]))
    assert not same_answer(gold, QueryResult(["tag"], [("P-101",), ("P-102",)]))


def test_template_backend_answers_known_question(graph):
    bot = Assistant(backend="templates", graph=graph)
    reply = bot.ask("How many alerts were raised on P-101?")
    assert reply.answerable and reply.result.rows[0][0] > 0
    assert not bot.ask("What is the meaning of life?").answerable


# ----------------------------------------------------------- Claude backend ---
class FakeMessagesAPI(BaseHTTPRequestHandler):
    """Returns a bad query first, then a good one, to exercise self-correction."""
    requests: list[dict] = []

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeMessagesAPI.requests.append(body)
        n = len(FakeMessagesAPI.requests)
        if "output_config" in body and "format" in body["output_config"]:
            sparql = ("SELECT ?x WHERE { ?x " if n == 1 else
                      "SELECT (COUNT(?a) AS ?n) WHERE { ?a a sf:AlertEpisode }")
            text = json.dumps({"answerable": True, "sparql": sparql, "explanation": "count"})
        else:
            text = "There were several alerts."
        payload = {
            "id": f"msg_{n}", "type": "message", "role": "assistant", "model": body["model"],
            "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
            "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 10},
        }
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def test_claude_backend_with_self_correction(graph, monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), FakeMessagesAPI)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY"):
        monkeypatch.delenv(var, raising=False)
    try:
        bot = Assistant(backend="claude", graph=graph)
        reply = bot.ask("How many alerts in total?")
    finally:
        server.shutdown()
    assert reply.attempts == 2                       # first query was broken, then fixed
    assert reply.result.rows[0][0] > 0
    assert reply.answer == "There were several alerts."
    first = FakeMessagesAPI.requests[0]
    assert first["fallbacks"] == "default"
    assert first["output_config"]["format"]["type"] == "json_schema"
    assert "ONTOLOGY" in first["system"][0]["text"]
    assert "failed with this error" in json.dumps(FakeMessagesAPI.requests[1]["messages"])
