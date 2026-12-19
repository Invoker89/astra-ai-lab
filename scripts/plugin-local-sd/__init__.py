"""Local image generation backend on the tablet.

Routes ``image_generate`` to the on-device npu-helper (127.0.0.1:9120) which runs
stable-diffusion.cpp on the Adreno GPU (SD-Turbo / SDXL-Turbo, optional Real-ESRGAN HQ).
No API keys and no network access needed.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

from agent.image_gen_provider import (
    DEFAULT_ASPECT_RATIO,
    error_response,
    resolve_aspect_ratio,
    success_response,
)
from plugins.image_gen._common import StaticImageGenProvider

logger = logging.getLogger(__name__)

PROVIDER_ID = "local-sd"
HERMES_HOME = os.environ.get("HERMES_HOME") or "/data/data/com.termux/files/home/.hermes"
IMAGES_DIR = os.path.join(HERMES_HOME, "images")
HELPER_URL = os.environ.get("LOCAL_SD_HELPER_URL", "http://127.0.0.1:9120").rstrip("/")

# aspect_ratio -> (width, height) for the direct generation path (<= 768 direct max)
_SIZES = {
    "sd-turbo": {"landscape": (768, 512), "square": (512, 512), "portrait": (512, 768)},
    "sdxl": {"landscape": (768, 512), "square": (512, 512), "portrait": (512, 768)},
}
# HQ-режим (upscale=True): helper генерирует базу <=768 и апскейлит Real-ESRGAN x4 + LANCZOS
_HQ_SIZES = {
    "sd-turbo": {"landscape": (1024, 768), "square": (1024, 1024), "portrait": (768, 1024)},
    "sdxl": {"landscape": (1536, 1024), "square": (1024, 1024), "portrait": (1024, 1536)},
}


def _http_json(url: str, body: Optional[dict] = None, timeout: float = 15.0) -> tuple[int, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url, data=data, method="POST" if data is not None else "GET",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, raw


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


class LocalSDImageGenProvider(StaticImageGenProvider):
    provider_id = PROVIDER_ID
    label = "Локальный SD (планшет)"
    models = {
        "sd-turbo": {
            "display": "SD-Turbo · быстро",
            "speed": "~45–70 с",
            "strengths": "512–768 px, Adreno GPU (turnip), без сети",
            "price": "локально",
        },
        "sdxl": {
            "display": "SDXL-Turbo · портреты",
            "speed": "~2–3 мин",
            "strengths": "Портреты 512×768, детали; NPU на паузе",
            "price": "локально",
        },
    }
    default_model_id = "sd-turbo"

    def get_setup_schema(self) -> dict[str, Any]:
        return {
            "name": "Локальный SD (планшет)",
            "badge": "local",
            "tag": "SD-Turbo / SDXL-Turbo на Adreno GPU через npu-helper 9120 (без API-ключей)",
            "env_vars": [],
        }

    def capabilities(self) -> dict[str, Any]:
        return {"modalities": ["text"], "max_reference_images": 0, "supports_upscale": True}

    def is_available(self) -> bool:
        try:
            status, data = _http_json(HELPER_URL + "/sd/status", timeout=3.0)
            if status != 200 or not isinstance(data, dict):
                return False
            models = data.get("models") or []
            return any(bool(m.get("ready")) for m in models if isinstance(m, dict))
        except Exception:
            return False

    def _helper_ready(self, model_id: str) -> bool:
        try:
            status, data = _http_json(HELPER_URL + "/sd/status", timeout=3.0)
            if status != 200 or not isinstance(data, dict):
                return False
            for m in data.get("models") or []:
                if isinstance(m, dict) and m.get("id") == model_id:
                    return bool(m.get("ready"))
        except Exception:
            pass
        return False

    def generate(
        self,
        prompt: str,
        aspect_ratio: str = DEFAULT_ASPECT_RATIO,
        *,
        image_url: Optional[str] = None,
        reference_image_urls: Optional[list[str]] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        aspect = resolve_aspect_ratio(aspect_ratio)
        model_id = str(kwargs.get("model") or self.default_model_id or "sd-turbo").strip().lower()
        if model_id not in _SIZES:
            model_id = "sd-turbo"
        fail = lambda error, error_type="provider_error": error_response(
            error=error, error_type=error_type, provider=PROVIDER_ID, model=model_id,
            prompt=prompt if isinstance(prompt, str) else "", aspect_ratio=aspect,
        )
        if not isinstance(prompt, str) or not prompt.strip():
            return fail("Prompt is required and must be a non-empty string", "invalid_argument")
        if image_url or reference_image_urls:
            return fail(
                "Локальный SD (image_gen.provider=local-sd) не поддерживает генерацию по референсу/редактирование — уберите image_url/reference_image_urls.",
                "modality_unsupported",
            )
        if not self._helper_ready(model_id):
            return fail(
                "Локальная модель %s не готова: проверьте файлы в ~/.hermes/sd и npu-helper." % model_id,
                "provider_unavailable",
            )
        up_kw = kwargs.get("upscale")
        want_upscale = bool(up_kw) or (aspect == "portrait" and up_kw is not False)
        sizes = _HQ_SIZES[model_id] if want_upscale else _SIZES[model_id]
        width, height = sizes[aspect]
        body = {
            "prompt": prompt.strip()[:1500],
            "width": width,
            "height": height,
            "steps": 4,
            "seed": -1,
            "model": model_id,
        }
        try:
            status, resp = _http_json(HELPER_URL + "/sd/generate", body, timeout=20.0)
        except Exception as exc:
            return fail("Не удалось связаться с npu-helper: %s" % exc, "connection_error")
        if status not in (200, 202) or not isinstance(resp, dict) or not resp.get("ok", True):
            detail = ""
            if isinstance(resp, dict):
                detail = str(resp.get("error") or resp.get("message") or "")
            elif isinstance(resp, str):
                detail = resp[:200]
            return fail("npu-helper отклонил генерацию (HTTP %s): %s" % (status, detail), "provider_error")
        job = _as_dict(resp.get("job")) or _as_dict(resp)
        jid = str(job.get("id") or "")
        deadline = time.time() + (900.0 if want_upscale else 480.0)
        last = job
        while time.time() < deadline:
            try:
                st, data = _http_json(HELPER_URL + "/sd/status", timeout=10.0)
            except Exception as exc:
                return fail("Потеряна связь с npu-helper во время генерации: %s" % exc, "connection_error")
            if st != 200 or not isinstance(data, dict):
                return fail("npu-helper вернул некорректный статус (HTTP %s)" % st, "provider_error")
            job = _as_dict(data.get("job"))
            last = job
            stage = str(job.get("stage") or "")
            if jid and job.get("id") and str(job.get("id")) != jid:
                return fail("npu-helper запустил другую задачу (%s)" % job.get("id"), "provider_error")
            if stage == "done":
                fname = str(job.get("file") or "").strip()
                path = os.path.join(IMAGES_DIR, fname) if fname else ""
                if not fname or not os.path.isfile(path) or os.path.getsize(path) <= 1000:
                    return fail("Генерация завершилась, но файл изображения не найден: %r" % fname, "io_error")
                extra = {
                    "seconds": job.get("seconds"),
                    "width": job.get("width"),
                    "height": job.get("height"),
                    "steps": job.get("steps"),
                    "message": job.get("message") or "",
                    "local_provider": True,
                    "upscaled": bool(want_upscale),
                }
                return success_response(
                    image=path, model=model_id, prompt=prompt, aspect_ratio=aspect,
                    provider=PROVIDER_ID, extra=extra,
                )
            if stage == "error":
                return fail(str(job.get("error") or job.get("message") or "ошибка генерации"), "provider_error")
            time.sleep(1.5)
        return fail(
            "Таймаут ожидания генерации (%d с); последний этап: %s %s%%" % (
                int(900 if want_upscale else 480), last.get("stage"), last.get("percent")),
            "timeout",
        )


def register(ctx) -> None:
    ctx.register_image_gen_provider(LocalSDImageGenProvider())
