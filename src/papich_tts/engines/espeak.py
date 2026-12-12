"""eSpeak NG — the classic robotic formant synthesizer, offline, ~100 languages."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from .base import Engine, Voice

# Base language code -> espeak-ng voice name, where they differ.
LANG_MAP = {"zh": "cmn", "uk": "uk", "be": "be", "kk": "kk", "hy": "hy", "ka": "ka"}

VARIANTS = {
    "m1": ("Робот (муж. 1)", "Классический eSpeak"),
    "m3": ("Робот (муж. 3)", "Ниже и грубее"),
    "m7": ("Робот (муж. 7)", "Мягкий мужской"),
    "f2": ("Робот (жен. 2)", "Женский"),
    "f4": ("Робот (жен. 4)", "Женский, выше"),
    "croak": ("Хрип", "Хриплый"),
    "whisper": ("Шёпот", "Шепчет"),
    "klatt": ("Klatt", "Старый синтезатор Klatt"),
}


class EspeakEngine(Engine):
    name = "espeak"
    title = "eSpeak NG"
    native_speed = True

    def __init__(self, cfg, downloader) -> None:
        super().__init__(cfg, downloader)
        self.binary = None
        for candidate in (cfg.espeak.binary, "espeak-ng", "espeak"):
            if candidate and shutil.which(candidate):
                self.binary = candidate
                break

    def check(self) -> str | None:
        if not self.cfg.espeak.enabled:
            return "disabled in config"
        if self.binary is None:
            return "espeak-ng binary not found"
        return None

    def voices(self) -> list[Voice]:
        return [Voice(self.name, k, n, d) for k, (n, d) in VARIANTS.items()]

    async def synthesize(
        self, text: str, voice: Voice, speed: float, lang: str, out_dir: Path
    ) -> Path:
        assert self.binary is not None
        path = self.new_path(out_dir, "wav")
        wpm = int(max(80, min(175 * speed, 500)))
        proc = await asyncio.create_subprocess_exec(
            self.binary,
            "-v", f"{LANG_MAP.get(lang, lang)}+{voice.id}",
            "-s", str(wpm),
            "-b", "1",
            "-w", str(path),
            "--stdin",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, err = await proc.communicate(text.encode())
        if proc.returncode != 0 or not path.exists() or path.stat().st_size < 100:
            path.unlink(missing_ok=True)
            raise RuntimeError(f"espeak failed: {err.decode(errors='replace')[-300:]}")
        return path
