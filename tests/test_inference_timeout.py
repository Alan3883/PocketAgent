import http.client
import json
from types import SimpleNamespace

import pytest

from pocketagent import engine, model
from pocketagent.graph import run_graph
from pocketagent.state import Capsule


def test_request_timeout_configuration(monkeypatch):
    monkeypatch.delenv(model.REQUEST_TIMEOUT_ENV, raising=False)
    assert model.LocalModel().timeout == 180
    monkeypatch.setenv(model.REQUEST_TIMEOUT_ENV, "95.5")
    assert model.LocalModel().timeout == 95.5
    assert model.LocalModel(timeout=4).timeout == 4
    for invalid in ("0", "-1", "nan", "inf", "invalid"):
        monkeypatch.setenv(model.REQUEST_TIMEOUT_ENV, invalid)
        with pytest.raises(model.ModelError, match="finite positive"):
            model.LocalModel()


@pytest.mark.parametrize(("failure", "expected", "message"), [
    (TimeoutError(), model.RequestTimeout, "timed out"),
    (ConnectionRefusedError(), model.ConnectionFailure, "connection failed"),
    (http.client.BadStatusLine("bogus"), model.InvalidResponse, "Invalid local inference response"),
    (None, model.InvalidResponse, "Invalid local inference response"),
])
def test_request_failures_have_distinct_diagnostics(monkeypatch, failure, expected, message):
    class Connection:
        def __init__(self, _host, _port, *, timeout):
            assert timeout == 18.5

        def request(self, *_args):
            if failure is not None:
                raise failure

        def getresponse(self):
            return SimpleNamespace(status=200, read=lambda _: b"not JSON")

        def close(self):
            closed.append(True)

    closed = []
    monkeypatch.setattr(model.http.client, "HTTPConnection", Connection)
    monkeypatch.setattr(model, "time", SimpleNamespace(monotonic=lambda: 100))
    client = model.LocalModel(timeout=180)
    client.deadline = 118.5
    with pytest.raises(expected, match=message):
        client.request("/v1/chat/completions")
    assert closed == [True]


def test_exhausted_deadline_skips_the_connection(monkeypatch):
    clock = SimpleNamespace(monotonic=lambda: 100)
    monkeypatch.setattr(model, "time", clock)
    monkeypatch.setattr(model.http.client, "HTTPConnection", lambda *_a, **_k: pytest.fail("unexpected HTTP call"))
    client = model.LocalModel(timeout=180)
    client.deadline = 100
    with pytest.raises(model.Overflow, match="budget expired"):
        client.request("/v1/chat/completions")


@pytest.mark.parametrize("remaining_ms", [None, 5000])
def test_synthesis_lease_preserves_the_remaining_persistent_budget(root, task, scripted, monkeypatch, remaining_ms):
    client = model.LocalModel(timeout=180)
    client.metadata = {"model": "Qwen3.5-4B-Q4_K_M.gguf", "template_sha256": "test",
                       "backend": "test", "mode": client.mode}
    monkeypatch.setattr(client, "count_tokens", lambda _: 200)
    seconds = 1000.0

    def monotonic():
        return seconds

    clock = SimpleNamespace(monotonic=monotonic)
    monkeypatch.setattr(engine, "time", clock)
    monkeypatch.setattr(model, "time", clock)

    with Capsule.open(root, task) as cap:
        prefix = run_graph(engine.Engine(cap, scripted), steps=4)
        assert prefix.status == "PAUSED" and prefix.return_to == "VERIFYING"
        if remaining_ms is not None:
            with cap.change(prefix, "test_previously_consumed_time") as n:
                n.usage.active_ms = n.limits.active_ms - remaining_ms
        before = cap.load()
        draft = scripted.synthesize({
            "contract": before.contract.model_dump(), "evidence": [value for _, value in cap.objects("evidence")],
        })
        requests = []

        class Connection:
            def __init__(self, _host, _port, *, timeout):
                requests.append(timeout)
                assert cap.load().usage.lease_ms == (remaining_ms or 180000)

            def request(self, _method, path, *_args):
                nonlocal seconds
                assert path == "/v1/chat/completions"
                if remaining_ms is not None:
                    seconds += remaining_ms / 1000
                    raise TimeoutError
                seconds += 60.039

            def getresponse(self):
                body = {"choices": [{"finish_reason": "stop", "message": {"content": draft.model_dump_json()}}]}
                return SimpleNamespace(status=200, read=lambda _: json.dumps(body).encode())

            def close(self):
                pass

        monkeypatch.setattr(model.http.client, "HTTPConnection", Connection)
        runtime = engine.Engine(cap, client)
        try:
            runtime.begin()
            runtime.advance()
            after = cap.load()
            assert requests == [remaining_ms / 1000 if remaining_ms else 180]
            assert after.limits == before.limits
            assert after.usage.iterations == before.usage.iterations + 1 and after.usage.lease_ms == 0
            assert after.usage.tools == before.usage.tools
            assert after.usage.active_ms - before.usage.active_ms == (remaining_ms or 60039)
            assert not after.approval and not cap.effect_ledger()
            if remaining_ms is None:
                assert after.status == "VERIFYING" and after.artifact
            else:
                assert after.status == "PAUSED" and not after.artifact
                assert "timed out" in after.reason
                runtime.begin()
                runtime.advance()
                assert cap.load().usage.active_ms == before.limits.active_ms
                assert requests == [5]
        finally:
            runtime.corpus.close()
