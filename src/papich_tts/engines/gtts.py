"""Google Translate TTS (the voice of Google Translate, via gTTS). Free, no key."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

from .base import Engine, Voice

# gTTS wants regional codes for a few languages.
LANG_MAP = {"zh": "zh-CN", "pt": "pt", "he": "iw"}

VOICES = [
    Voice("gtts", "translate", "Google Переводчик", "Голос Google Translate"),
    Voice("gtts", "translate-slow", "Google Переводчик (медленно)", "Медленная озвучка"),
]


class GttsEngine(Engine):
    name = "gtts"
    title = "Google Translate"

    def check(self) -> str | None:
        if not self.cfg.gtts.enabled:
            return "disabled in config"
        if importlib.util.find_spec("gtts") is None:
            return "python module 'gtts' is not installed"
        return None

    def voices(self) -> list[Voice]:
        return VOICES

    def get_voice(self, voice_id: str) -> Voice | None:
        # Backwards compatible ids: "gtts:ru" etc. mean the default voice.
        return super().get_voice(voice_id) or (VOICES[0] if len(voice_id) <= 5 else None)

    async def synthesize(
        self, text: str, voice: Voice, speed: float, lang: str, out_dir: Path
    ) -> Path:
        from gtts import gTTS

        path = self.new_path(out_dir, "mp3")
        tts = gTTS(
            text=text,
            lang=LANG_MAP.get(lang, lang),
            tld=self.cfg.gtts.tld,
            slow=voice.id.endswith("-slow"),
        )
        await asyncio.to_thread(tts.save, str(path))
        return path
