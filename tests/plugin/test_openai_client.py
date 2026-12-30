import json

import pytest
import requests
from octoprint_ai.openai_client import OpenAIClient, OpenAIError

KEY = "sk-secret-123"
DESIGN = {
    "status": "ready",
    "question": "",
    "title": "Box",
    "summary": "A box.",
    "assumptions": ["Walls are 2 mm"],
    "assembly_requirements": [],
    "expected_size_mm": {"x": 10, "y": 20, "z": 30},
    "part_count": 1,
    "code": "cube([10,20,30]);",
}


class FakeHttp:
    def __init__(self, status=200, body=None, error=None):
        self.status, self.body, self.error, self.calls = status, body, error, []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if self.error:
            raise self.error
        response = requests.Response()
        response.status_code = self.status
        response._content = (
            self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode()
        )
        return response


def message(text):
    return {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}


def client(**kwargs):
    http = FakeHttp(**kwargs)
    return OpenAIClient(KEY, session=http), http


def test_design_sends_the_request_and_reads_the_answer():
    c, http = client(body=message(json.dumps(DESIGN)))
    design = c.design("some-model", "rules", [{"role": "user", "content": "a box"}])
    assert design["code"] == "cube([10,20,30]);"
    assert design["expected_size"] == [10, 20, 30]
    method, url, kwargs = http.calls[0]
    assert (method, url) == ("POST", "https://api.openai.com/v1/responses")
    assert kwargs["json"]["model"] == "some-model"
    assert kwargs["json"]["instructions"] == "rules"
    assert kwargs["json"]["store"] is False
    assert kwargs["json"]["text"]["format"]["strict"] is True
    assert kwargs["headers"]["Authorization"] == f"Bearer {KEY}"


@pytest.mark.parametrize("text", ["", "not json", "{}", "[]", "null"])
def test_unexpected_answers_are_explained(text):
    c, _ = client(body=message(text))
    with pytest.raises(OpenAIError, match="expected format"):
        c.design("m", "", [])


def test_refusal_and_cut_off_answers():
    c, _ = client(
        body={"output": [{"type": "message", "content": [{"type": "refusal", "refusal": "No."}]}]}
    )
    with pytest.raises(OpenAIError, match="declined"):
        c.design("m", "", [])
    usage = {"input_tokens": 9, "output_tokens": 16}
    c, _ = client(body={"status": "incomplete", "output": [], "usage": usage})
    recorded = []
    with pytest.raises(OpenAIError, match="cut off"):
        c.design("m", "", [], lambda model, counts: recorded.append((model, counts)))
    assert recorded == [("m", usage)]


def test_blank_description_does_not_lose_the_design():
    c, _ = client(body=message(json.dumps({**DESIGN, "summary": " "})))
    assert c.design("m", "", [])["summary"] == "Box"


def test_nothing_needed_is_not_an_assembly_requirement():
    items = ["None", "n/a", "No assembly required.", " ", "Two M3 screws", "No. 6 screws"]
    c, _ = client(body=message(json.dumps({**DESIGN, "assembly_requirements": items})))
    assert c.design("m", "", [])["assembly_requirements"] == ["Two M3 screws", "No. 6 screws"]


@pytest.mark.parametrize(
    "reply,recorded",
    [
        ({"error": requests.ReadTimeout()}, [("m", None)]),
        ({"error": requests.ConnectionError()}, [("m", None)]),
        ({"error": requests.ConnectTimeout()}, []),
        ({"status": 401, "body": {}}, []),
    ],
)
def test_unanswered_requests_make_the_cost_unknown(reply, recorded):
    c, _ = client(**reply)
    seen = []
    with pytest.raises(OpenAIError):
        c.design("m", "", [], lambda model, usage: seen.append((model, usage)))
    assert seen == recorded


@pytest.mark.parametrize(
    "status,body,expected",
    [
        (401, {"error": {"message": f"Bad key {KEY}"}}, "rejected the API key"),
        (429, {"error": {"code": "insufficient_quota"}}, "no credit"),
        (429, {"error": {"code": "rate_limit_exceeded"}}, "rate limit"),
        (500, b"<html>", "having problems"),
        (400, {"error": {"message": f"Bad model, key {KEY}"}}, "Bad model"),
        (404, [], "404"),
    ],
)
def test_errors_are_plain_and_never_show_the_key(status, body, expected):
    c, _ = client(status=status, body=body)
    with pytest.raises(OpenAIError, match=expected) as e:
        c.list_models()
    assert KEY not in str(e.value)


@pytest.mark.parametrize("error", [requests.ConnectionError(KEY), requests.Timeout(KEY)])
def test_network_errors(error):
    c, _ = client(error=error)
    with pytest.raises(OpenAIError) as e:
        c.list_models()
    assert KEY not in str(e.value)


def test_only_text_models_are_listed():
    ids = ["gpt-6.3-astra", "gpt-transcribe", "gpt-image-2", "o3", "text-embedding-3-small", "sora-2"]
    c, _ = client(body={"data": [{"id": i} for i in ids]})
    assert c.list_models() == ["gpt-6.3-astra", "o3"]


def test_transcribe():
    c, http = client(body={"text": " a hook "})
    assert c.transcribe(b"audio", "audio/webm") == "a hook"
    assert http.calls[0][2]["files"]["file"][0] == "recording.webm"
    with pytest.raises(OpenAIError, match="format"):
        c.transcribe(b"x", "text/plain")
