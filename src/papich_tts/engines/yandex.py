"""Yandex SpeechKit — Алёна, Филипп, Эрмил... (needs an API key)."""

from __future__ import annotations

from pathlib import Path

import aiohttp

from .base import Engine, Voice, split_text

LOCALES = {"ru": "ru-RU", "en": "en-US", "kk": "kk-KK", "uz": "uz-UZ", "de": "de-DE", "he": "he-IL"}


def _v(vid: str, name: str, desc: str, lang: str = "ru") -> Voice:
    return Voice("yandex", vid, name, desc, (lang,))


VOICES = [
    _v("alena", "Алёна", "Женский"),
    _v("filipp", "Филипп", "Мужской"),
    _v("ermil", "Эрмил", "Мужской"),
    _v("jane", "Джейн", "Женский"),
    _v("madirus", "Мадирус", "Мужской"),
    _v("omazh", "Омаж", "Женский"),
    _v("zahar", "Захар", "Мужской"),
    _v("john", "John", "English", "en"),
    _v("amira", "Амира", "Қазақша", "kk"),
    _v("madi", "Мади", "Қазақша", "kk"),
    _v("nigora", "Nigora", "Oʻzbekcha", "uz"),
    _v("lea", "Lea", "Deutsch", "de"),
]


class YandexEngine(Engine):
    name = "yandex"
    title = "Yandex SpeechKit"
    native_speed = True

    def check(self) -> str | None:
        if not self.cfg.yandex.enabled:
            return "disabled in config"
        if not self.cfg.yandex.api_key:
            return "YANDEX_API_KEY is not set"
        return None

    def voices(self) -> list[Voice]:
        return VOICES

    async def synthesize(
        self, text: str, voice: Voice, speed: float, lang: str, out_dir: Path
    ) -> Path:
        headers = {"Authorization": f"Api-Key {self.cfg.yandex.api_key}"}
        locale = LOCALES.get((voice.languages or ("ru",))[0], "ru-RU")
        path = self.new_path(out_dir, "ogg")
        timeout = aiohttp.ClientTimeout(total=60)
        async with aiohttp.ClientSession(timeout=timeout, headers=headers, trust_env=True) as s:
            with open(path, "wb") as fh:
                for chunk in split_text(text, 4500):
                    data = {
                        "text": chunk,
                        "lang": locale,
                        "voice": voice.id,
                        "speed": f"{max(0.1, min(3.0, speed)):.2f}",
                        "format": "oggopus",
                    }
                    if self.cfg.yandex.folder_id:
                        data["folderId"] = self.cfg.yandex.folder_id
                    async with s.post(self.cfg.yandex.url, data=data) as resp:
                        if resp.status != 200:
                            body = (await resp.text(errors="replace"))[:200]
                            raise RuntimeError(f"Yandex TTS failed: HTTP {resp.status} {body}")
                        fh.write(await resp.read())
        return path
