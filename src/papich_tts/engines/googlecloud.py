"""Google Cloud Text-to-Speech (WaveNet voices). Needs ``GOOGLE_TTS_API_KEY``."""

from __future__ import annotations

import base64
from pathlib import Path

import aiohttp

from .base import Engine, Voice, lang_of, split_text


def _v(vid: str, name: str, desc: str) -> Voice:
    return Voice("google", vid, name, desc, (lang_of(vid),))


VOICES = [
    _v("ru-RU-Wavenet-D", "Google WaveNet D", "Русский, мужской"),
    _v("ru-RU-Wavenet-B", "Google WaveNet B", "Русский, мужской"),
    _v("ru-RU-Wavenet-A", "Google WaveNet A", "Русский, женский"),
    _v("ru-RU-Wavenet-C", "Google WaveNet C", "Русский, женский"),
    _v("ru-RU-Wavenet-E", "Google WaveNet E", "Русский, женский"),
    _v("uk-UA-Wavenet-A", "Google WaveNet (UA)", "Українська"),
    _v("en-US-Wavenet-D", "Google WaveNet (EN)", "English (US)"),
    _v("de-DE-Wavenet-B", "Google WaveNet (DE)", "Deutsch"),
]


class GoogleCloudEngine(Engine):
    name = "google"
    title = "Google Cloud TTS"
    native_speed = True

    def check(self) -> str | None:
        if not self.cfg.google.enabled:
            return "disabled in config"
        if not self.cfg.google.api_key:
            return "GOOGLE_TTS_API_KEY is not set"
        return None

    def voices(self) -> list[Voice]:
        return VOICES

    async def synthesize(
        self, text: str, voice: Voice, speed: float, lang: str, out_dir: Path
    ) -> Path:
        url = f"{self.cfg.google.url}?key={self.cfg.google.api_key}"
        path = self.new_path(out_dir, "ogg")
        timeout = aiohttp.ClientTimeout(total=60)
        async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as s:
            with open(path, "wb") as fh:
                for chunk in split_text(text, 4500):
                    body = {
                        "input": {"text": chunk},
                        "voice": {"languageCode": voice.id[:5], "name": voice.id},
                        "audioConfig": {
                            "audioEncoding": "OGG_OPUS",
                            "speakingRate": max(0.25, min(4.0, speed)),
                        },
                    }
                    async with s.post(url, json=body) as resp:
                        if resp.status != 200:
                            err = (await resp.text(errors="replace"))[:200]
                            raise RuntimeError(f"Google TTS failed: HTTP {resp.status} {err}")
                        fh.write(base64.b64decode((await resp.json())["audioContent"]))
        return path
