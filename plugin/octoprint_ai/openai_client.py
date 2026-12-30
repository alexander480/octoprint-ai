"""The only code that talks to OpenAI."""

import json
import re

import requests

DEFAULT_BASE_URL = "https://api.openai.com/v1"
TRANSCRIBE_MODEL = "gpt-transcribe"

DESIGN_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["ready", "needs_clarification"]},
        "question": {"type": "string"},
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "assembly_requirements": {"type": "array", "items": {"type": "string"}},
        "expected_size_mm": {
            "type": "object",
            "properties": {axis: {"type": "number"} for axis in "xyz"},
            "required": ["x", "y", "z"],
            "additionalProperties": False,
        },
        "part_count": {"type": "integer"},
        "code": {"type": "string"},
    },
    "required": [
        "status",
        "question",
        "title",
        "summary",
        "assumptions",
        "assembly_requirements",
        "expected_size_mm",
        "part_count",
        "code",
    ],
    "additionalProperties": False,
}

# The model list also holds speech, image and search models, which cannot write CAD code.
# "Nothing needed" written as a list entry instead of an empty list.
_NOTHING = re.compile(
    r"(none|n/?a|nothing|not applicable|no (assembly|hardware|adhesives?|supplies|extra parts))"
    r"( (is |are )?(needed|required))?\.?",
    re.IGNORECASE,
)
_TEXT_MODEL = re.compile(r"^(gpt-|o\d|chatgpt-)")
_OTHER_MODEL = re.compile(
    r"audio|realtime|transcribe|tts|image|search|embedding|moderation|instruct|live|whisper"
)

AUDIO_EXTENSIONS = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
}


class OpenAIError(Exception):
    """The message is written for the user and never contains the key."""

    # True when OpenAI may still charge for a request that got no answer.
    cost_unknown = False


class OpenAIClient:
    def __init__(self, api_key, base_url=DEFAULT_BASE_URL, session=None):
        self._key = api_key
        self._base = base_url.rstrip("/")
        self._http = session or requests

    def list_models(self):
        data = self._request("GET", "/models", timeout=20).get("data", [])
        ids = [m["id"] for m in data if isinstance(m, dict) and isinstance(m.get("id"), str)]
        return [i for i in ids if _TEXT_MODEL.search(i) and not _OTHER_MODEL.search(i)]

    def design(self, model, instructions, messages, record_usage=None):
        request = {
            "model": model,
            "instructions": instructions,
            "input": messages,
            "store": False,
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "printable_part",
                    "strict": True,
                    "schema": DESIGN_SCHEMA,
                }
            },
        }
        try:
            reply = self._request("POST", "/responses", timeout=300, json=request)
        except OpenAIError as e:
            if record_usage and e.cost_unknown:
                record_usage(model, None)
            raise
        if record_usage:
            record_usage(reply.get("model") or model, reply.get("usage"))
        return parse_design(reply)

    def transcribe(self, audio, mime_type):
        extension = AUDIO_EXTENSIONS.get(mime_type)
        if not extension:
            raise OpenAIError("This browser records audio in a format that is not supported.")
        reply = self._request(
            "POST",
            "/audio/transcriptions",
            timeout=60,
            data={"model": TRANSCRIBE_MODEL},
            files={"file": (f"recording.{extension}", audio, mime_type)},
        )
        return str(reply.get("text", "")).strip()

    def _request(self, method, path, timeout, **kwargs):
        try:
            response = self._http.request(
                method,
                self._base + path,
                headers={"Authorization": f"Bearer {self._key}"},
                timeout=(10, timeout),
                **kwargs,
            )
        except (requests.RequestException, UnicodeError) as e:
            error = OpenAIError(
                "OpenAI took too long to answer. Try again."
                if isinstance(e, requests.Timeout)
                else "Could not reach OpenAI. Check the internet connection."
            )
            error.cost_unknown = isinstance(e, requests.RequestException) and not isinstance(
                e, requests.ConnectTimeout
            )
            raise error from None

        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if response.status_code >= 400:
            raise OpenAIError(self._explain(response.status_code, body))
        return body

    def _explain(self, status, body):
        error = body.get("error") if isinstance(body.get("error"), dict) else {}
        if status == 401:
            return "OpenAI rejected the API key. Save a new one in the settings."
        if status == 429 and error.get("code") == "insufficient_quota":
            return "This OpenAI account has no credit left."
        if status == 429:
            return "OpenAI's rate limit was reached. Wait a moment and try again."
        if status >= 500:
            return "OpenAI is having problems right now. Try again later."
        detail = str(error.get("message") or "").replace(self._key, "[key]")[:300]
        return f"OpenAI refused the request ({status}). {detail}".strip()


def parse_design(reply):
    if reply.get("status") == "incomplete":
        raise OpenAIError("The answer was cut off. Try a simpler part or another model.")

    text = ""
    for item in reply.get("output") or []:
        if item.get("type") != "message":
            continue
        for part in item.get("content") or []:
            if part.get("type") == "refusal":
                raise OpenAIError(f"The model declined this request: {part.get('refusal', '')}")
            if part.get("type") == "output_text":
                text += part.get("text", "")

    try:
        design = json.loads(text)
        size = design["expected_size_mm"]
        title = str(design["title"]).strip()[:80] or "Untitled part"
        parsed = {
            "status": design["status"],
            "question": str(design["question"]).strip(),
            "title": title,
            "summary": design["summary"].strip() or title,
            "assumptions": [str(a) for a in design["assumptions"]],
            "assembly_requirements": [
                item.strip()
                for item in design["assembly_requirements"]
                if item.strip() and not _NOTHING.fullmatch(item.strip())
            ],
            "expected_size": [float(size[axis]) for axis in "xyz"],
            "part_count": int(design["part_count"]),
            "code": str(design["code"]),
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        raise OpenAIError("The model's answer was not in the expected format. Try again.") from None
    return parsed
