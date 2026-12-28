"""VisionPsy2 client: the only component in Capri that is given pixels.

Talks to llama-server's OpenAI-compatible endpoint. Images are placed before
the text in the user message, as the model card requires.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import socket
import threading
import time
from collections import OrderedDict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import requests
from PIL import Image

from core import config
from core.errors import CapriError, Code


MEMORY_SIZE = 512
GRAMMAR_YES_NO ='root ::= "yes" | "no"'
GRAMMAR_NUMBER = 'root ::= [0-9] | [1-9] [0-9]'
GRAMMAR_NUMBER_LIST = 'root ::= "none" | n (" " n)*\nn ::= [1-9] | [1-9] [0-9]'
GRAMMAR_PICK ='root ::= "CLICK " ([1-9] | [1-9] [0-9]) | "STOP: not_found" | "STOP: ambiguous"'


@dataclass(frozen=True)
class VisionAnswer:
    text: str
    seconds: float
    prompt_tokens: int | None
    completion_tokens: int | None
    remembered: bool = False


def _shut(response: requests.Response) -> None:
    """Shut the socket under a response. Unlike response.close(), this doesn't wait for the thread reading it, so
    the read ends at once and llama-server sees the connection drop."""
    raw = getattr(response, "raw", None)
    sock = getattr(getattr(raw, "_connection", None), "sock", None)
    if sock is None:
        sock = getattr(getattr(getattr(getattr(raw, "_fp", None), "fp", None), "raw", None), "_sock", None)
    try:
        if sock is not None:
            sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


_gate = threading.Event()  # cleared while the server restarts; new requests wait for it
_gate.set()


def hold_requests() -> None:
    _gate.clear()


def release_requests() -> None:
    _gate.set()


class Cancel:
    """Stops VisionPsy2 requests at once. Closing the connection makes llama-server drop the work, except an image it
    is still reading: that can't be interrupted, so `cancel()` reports it and the caller may restart the server."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._open: set[requests.Response] = set()
        self._waiting: set[requests.Response] = set()  # no answer text yet: still reading the images

    def cancel(self) -> bool:
        """Stop every open request. True if the server was still reading images for one of them."""
        self._event.set()
        with self._lock:
            responses = list(self._open)
            busy = bool(self._waiting)
        for response in responses:
            _shut(response)
        return busy

    def is_set(self) -> bool:
        return self._event.is_set()

    def _add(self, response: requests.Response) -> None:
        with self._lock:
            self._open.add(response)
            self._waiting.add(response)
        if self._event.is_set():
            _shut(response)
            raise CapriError(Code.INTERRUPTED, "stopped")

    def _started(self, response: requests.Response) -> None:
        with self._lock:
            self._waiting.discard(response)

    def _remove(self, response: requests.Response) -> None:
        with self._lock:
            self._open.discard(response)
            self._waiting.discard(response)


def _fit(image: Image.Image, max_side: int) -> Image.Image:
    if max(image.size) <= max_side:
        return image
    scale = max_side / max(image.size)
    return image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)


def encode_image(image: Image.Image, max_side: int = config.MAX_MODEL_IMAGE_SIDE) -> str:
    buffer = io.BytesIO()
    _fit(image.convert("RGB"), max_side).save(buffer, format="PNG", optimize=False)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


class VisionClient:
    # Answers are deterministic (temperature 0, fixed seed), so the same question on the same image is asked once.
    _memory: OrderedDict[str, VisionAnswer] = OrderedDict()
    _memory_lock = threading.Lock()

    def __init__(self, base_url: str | None = None, timeout: float = config.VISION_REQUEST_TIMEOUT_S,
                 cancel: Cancel | None = None):
        self.base_url = base_url or f"http://{config.HOST}:{config.VISION_PORT}"
        self.timeout = timeout
        self.cancel = cancel  # when given, requests stream so they can be dropped mid-way

    def _payload(self, images: Sequence[Image.Image], prompt: str, max_tokens: int, stream: bool, max_side: int,
                 grammar: str | None = None, follow_up: str | None = None,
                 history: Sequence[tuple[str, str]] = ()) -> dict:
        content: list[dict] = [{"type": "image_url", "image_url": {"url": encode_image(img, max_side)}} for img in images]
        content.append({"type": "text", "text": prompt})
        messages: list[dict] = [{"role": "user", "content": content}]
        for question, answer in history:  # after the images, so the pre-read cache still matches
            messages.append({"role": "user", "content": question})
            messages.append({"role": "assistant", "content": answer})
        if follow_up is not None:
            messages.append({"role": "user", "content": follow_up})
        payload = {
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": config.TEMPERATURE,
            "seed": config.SEED,
            "stream": stream,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if grammar:
            payload["grammar"] = grammar
        return payload

    def prepare(self, images: Sequence[Image.Image], prompt: str, max_side: int = config.MAX_MODEL_IMAGE_SIDE) -> float:
        """Read the images and prompt ahead of the question, so a later `stream(..., follow_up=question)` with the
        same images and prompt starts from the server's cache instead of re-reading them."""
        started = time.monotonic()
        payload = self._payload(images, prompt, 0, False, max_side)
        payload["add_generation_prompt"] = False  # end exactly where the question message will begin
        if self.cancel is not None:
            self._collect(payload)
        else:
            self._post(payload, stream=False)
        return round(time.monotonic() - started, 2)

    def _events(self, response: requests.Response) -> Iterator[dict]:
        for raw in response.iter_lines(decode_unicode=True):
            if not raw or not raw.startswith("data:"):
                continue
            if self.cancel is not None:
                self.cancel._started(response)
            data = raw[5:].strip()
            if data == "[DONE]":
                return
            try:
                event = json.loads(data)
            except ValueError:
                continue
            if isinstance(event, dict):
                yield event

    def _opened(self, payload: dict) -> requests.Response:
        """A streaming request that `self.cancel` can drop."""
        if self.cancel is not None and self.cancel.is_set():
            raise CapriError(Code.INTERRUPTED, "stopped")
        response = self._post(payload, stream=True)
        if self.cancel is not None:
            self.cancel._add(response)
        return response

    def _closed(self, response: requests.Response) -> None:
        if self.cancel is not None:
            self.cancel._remove(response)
        response.close()

    def _collect(self, payload: dict) -> tuple[str, dict]:
        """Send a request as a stream and gather the whole answer: (text, usage)."""
        response = self._opened(dict(payload, stream=True, stream_options={"include_usage": True}))
        parts: list[str] = []
        usage: dict = {}
        try:
            for event in self._events(response):
                choices = event.get("choices") or []
                if choices:
                    parts.append((choices[0].get("delta") or {}).get("content") or "")
                usage = event.get("usage") or usage
        except Exception as error:
            if self.cancel is not None and self.cancel.is_set():
                raise CapriError(Code.INTERRUPTED, "stopped") from error
            raise CapriError(Code.MODEL_BAD_RESPONSE, f"stream broke: {error}") from error
        finally:
            self._closed(response)
        if self.cancel is not None and self.cancel.is_set():
            raise CapriError(Code.INTERRUPTED, "stopped")
        return "".join(parts), usage

    def _post(self, payload: dict, stream: bool) -> requests.Response:
        if not _gate.wait(self.timeout):
            raise CapriError(Code.MODEL_TIMEOUT, "the model server did not come back after a restart")
        try:
            response = requests.post(
                f"{self.base_url}/v1/chat/completions", json=payload, timeout=self.timeout, stream=stream
            )
        except requests.Timeout as error:
            raise CapriError(Code.MODEL_TIMEOUT, str(error)) from error
        except requests.ConnectionError as error:
            raise CapriError(Code.SERVER_CRASHED, "connection refused") from error
        if response.status_code != 200:
            body = response.text[:300]
            if "memory" in body.lower() or "alloc" in body.lower():
                raise CapriError(Code.MODEL_OUT_OF_MEMORY, body)
            raise CapriError(Code.MODEL_BAD_RESPONSE, f"HTTP {response.status_code}: {body}")
        return response

    def ask(
        self,
        images: Sequence[Image.Image],
        prompt: str,
        max_tokens: int = 64,
        max_side: int = config.MAX_MODEL_IMAGE_SIDE,
        grammar: str | None = None,
    ) -> VisionAnswer:
        started = time.monotonic()
        payload = self._payload(images, prompt, max_tokens, False, max_side, grammar)
        key = hashlib.sha1(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
        with VisionClient._memory_lock:
            remembered = VisionClient._memory.get(key)
            if remembered is not None:
                VisionClient._memory.move_to_end(key)
                return VisionAnswer(remembered.text, 0.0, remembered.prompt_tokens, remembered.completion_tokens,
                                    remembered=True)
        if self.cancel is not None:
            text, usage = self._collect(payload)
        else:
            response = self._post(payload, stream=False)
            try:
                body = response.json()
                text = body["choices"][0]["message"].get("content") or ""
            except (ValueError, KeyError, IndexError, TypeError) as error:
                raise CapriError(Code.MODEL_BAD_RESPONSE, "unreadable JSON") from error
            usage = body.get("usage") or {}
        answer = VisionAnswer(
            text=text.strip(),
            seconds=round(time.monotonic() - started, 2),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )
        with VisionClient._memory_lock:
            VisionClient._memory[key] = answer
            while len(VisionClient._memory) > MEMORY_SIZE:
                VisionClient._memory.popitem(last=False)
        return answer

    def stream(
        self,
        images: Sequence[Image.Image],
        prompt: str,
        max_tokens: int = 768,
        max_side: int = config.MAX_MODEL_IMAGE_SIDE,
        follow_up: str | None = None,
        history: Sequence[tuple[str, str]] = (),
    ) -> Iterator[str]:
        response = self._opened(self._payload(images, prompt, max_tokens, True, max_side, follow_up=follow_up,
                                              history=history))
        try:
            for event in self._events(response):
                choices = event.get("choices") or []
                delta = (choices[0].get("delta") or {}).get("content") if choices else None
                if delta:
                    yield delta
        except Exception as error:
            if self.cancel is not None and self.cancel.is_set():
                raise CapriError(Code.INTERRUPTED, "stopped") from error
            raise
        finally:
            self._closed(response)
