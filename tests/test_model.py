import pytest

from pocketagent.model import FormatError, LocalModel, ModelError, Overflow


@pytest.mark.parametrize("url", ["https://127.0.0.1", "http://example.org", "http://localhost", "http://127.0.0.1/x",
                                 "http://user@127.0.0.1", "http://127.0.0.1?x", "http://[::1%25en0]", "http://127.0.0.1:0"])
def test_loopback_only(url):
    with pytest.raises(ModelError):
        LocalModel(url)


def test_complete_protocol(monkeypatch):
    model = LocalModel("http://[::1]:8080")
    paths = []
    def exchange(path, body=None):
        paths.append(path)
        if path == "/props":
            return {"chat_template": "fixture", "model_path": "test.gguf", "default_generation_settings": {"n_ctx": 8192}}
        if path == "/apply-template":
            assert "Response schema" in body["messages"][0]["content"]
            return {"prompt": "serialized including tools"}
        if path == "/tokenize":
            assert body["content"] == "serialized including tools"
            return {"tokens": [1, 2]}
        return {"choices": [{"finish_reason": "stop", "message": {"content": '{"tool":"list_files","step_id":"s"}'}}],
                "usage": {"prompt_tokens": 2, "completion_tokens": 7}}
    monkeypatch.setattr(model, "request", exchange)
    assert model.probe()["model"] == "test.gguf"
    assert model.propose_action({}).tool == "list_files"
    assert model.usage["prompt"] == 2 and paths == ["/props", "/apply-template", "/tokenize", "/v1/chat/completions"]


@pytest.mark.parametrize("content", ['[{},{}]', '{"tool":"x","step_id":"s","approved":true}', 'not json'])
def test_malformed_is_rejected(monkeypatch, content):
    model = LocalModel()
    monkeypatch.setattr(model, "count_tokens", lambda m: 10)
    monkeypatch.setattr(model, "request", lambda *a: {"choices": [{"finish_reason":"stop","message":{"content":content}}]})
    with pytest.raises(FormatError):
        model.propose_action({})


def test_overflow_skips_inference(monkeypatch):
    model = LocalModel()
    monkeypatch.setattr(model, "count_tokens", lambda m: 7000)
    with pytest.raises(Overflow):
        model.propose_action({})


def test_native_probe_rejects_batch(monkeypatch):
    model = LocalModel()
    fn = {"function":{"name":"list_files", "arguments":"{}"}}
    monkeypatch.setattr(model, "request", lambda *a: {"choices":[{"message":{"tool_calls":[fn,fn]}}]})
    with pytest.raises(FormatError):
        model.native_probe()


def test_action_grammar_binds_arg_shape_step_and_known_id():
    from pocketagent.model import action_grammar
    from pocketagent.tools import READ_TOOLS, describe
    context={"tools":describe(READ_TOOLS),"eligible_steps":["check"],"document_count":1,
             "files":[{"document_id":"dManual"}]}
    branches=action_grammar(context,{})["oneOf"]
    read=next(b for b in branches if b["properties"]["tool"]=={"const":"read_document"})
    props=read["properties"]
    assert props["step_id"]["enum"]==["check"] and props["arguments"]["required"]==["document_id"]
    assert props["arguments"]["properties"]["document_id"]["enum"]==["dManual"]
    assert props["arguments"]["additionalProperties"] is False
    context["document_count"]=100
    read=action_grammar(context,{})["oneOf"][1]
    assert "enum" not in read["properties"]["arguments"]["properties"]["document_id"]
