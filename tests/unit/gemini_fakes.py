"""A fake Gemini SDK for tests: records requests, replays scripted Interactions or exceptions."""

from typing import Any

# Not a credential. It has the key prefix so redaction is exercised, and is joined at run time
# so that no key-shaped text is stored in the repository.
SECRET = "".join(("AI", "za", "-NOT-A-REAL-KEY-unit-tests-only"))


class FakeInteractions:
    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        if not self.script:
            raise AssertionError("fake SDK has no more scripted replies")
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item(kwargs) if callable(item) else item


class FakeSdk:
    def __init__(self, *script: Any) -> None:
        self.interactions = FakeInteractions(list(script))

    @property
    def requests(self) -> list[dict[str, Any]]:
        return self.interactions.requests


class FakeApiError(Exception):
    """Shaped like google.genai.errors.APIError (``code``, ``message``, ``status``)."""

    def __init__(self, code: int, message: str = "", status: str = "") -> None:
        super().__init__(f"{code} {message} {SECRET}")
        self.code, self.message, self.status = code, message, status


class ReadTimeout(Exception):  # name-compatible with httpx.ReadTimeout
    pass


class ConnectError(Exception):  # name-compatible with httpx.ConnectError
    pass


def dump_step(d: dict[str, Any]) -> Any:
    """A response step object with attribute access and ``model_dump`` like the real SDK's."""

    class Step:
        def __init__(self, data: dict[str, Any]) -> None:
            self._d = data
            for k, v in data.items():
                setattr(self, k, v)

        def model_dump(self, **_: Any) -> dict[str, Any]:
            return dict(self._d)

    return Step(d)


def interaction(*steps: dict[str, Any], status: str = "completed") -> Any:
    class Interaction:
        pass

    i = Interaction()
    i.status = status  # type: ignore[attr-defined]
    i.steps = [dump_step(s) for s in steps]  # type: ignore[attr-defined]
    return i


def text(t: str) -> dict[str, Any]:
    return {"type": "model_output", "content": [{"type": "text", "text": t}]}


def fcall(call_id: str, name: str, **arguments: Any) -> dict[str, Any]:
    return {"type": "function_call", "id": call_id, "name": name, "arguments": arguments}


def thought(sig: str = "sig-1") -> dict[str, Any]:
    return {"type": "thought", "signature": sig}
