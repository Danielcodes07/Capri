"""VisionPsy2 client: the only component in Capri that is given pixels.

Talks to llama-server's OpenAI-compatible endpoint. Images are placed before
the text in the user message, as the model card requires.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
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

    def __init__(self, base_url: str | None = None, timeout: float = config.VISION_REQUEST_TIMEOUT_S):
        self.base_url = base_url or f"http://{config.HOST}:{config.VISION_PORT}"
        self.timeout = timeout

    def _payload(self, images: Sequence[Image.Image], prompt: str, max_tokens: int, stream: bool, max_side: int,
                 grammar: str | None = None, follow_up: str | None = None) -> dict:
        content: list[dict] = [{"type": "image_url", "image_url": {"url": encode_image(img, max_side)}} for img in images]
        content.append({"type": "text", "text": prompt})
        messages: list[dict] = [{"role": "user", "content": content}]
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
        self._post(payload, stream=False)
        return round(time.monotonic() - started, 2)

    def _post(self, payload: dict, stream: bool) -> requests.Response:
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
    ) -> Iterator[str]:
        response = self._post(self._payload(images, prompt, max_tokens, True, max_side, follow_up=follow_up), stream=True)
        for raw in response.iter_lines(decode_unicode=True):
            if not raw or not raw.startswith("data:"):
                continue
            data = raw[5:].strip()
            if data == "[DONE]":
                return
            try:
                delta = json.loads(data)["choices"][0].get("delta", {}).get("content")
            except (ValueError, KeyError, IndexError):
                continue
            if delta:
                yield delta
