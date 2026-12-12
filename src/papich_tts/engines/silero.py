"""Silero TTS — open-source Russian neural voices (aidar, baya, kseniya, xenia, eugene).

The model (``v4_ru.pt`` by default) is downloaded automatically from models.silero.ai.
"""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import threading
import wave
from pathlib import Path

from ..text import transliterate_latin
from .base import Engine, Voice, split_text

log = logging.getLogger(__name__)

SPEAKERS = {
    "aidar": ("Айдар", "Мужской"),
    "baya": ("Бая", "Женский"),
    "kseniya": ("Ксения", "Женский"),
    "xenia": ("Ксения 2", "Женский"),
    "eugene": ("Евгений", "Мужской"),
    "random": ("Случайный", "Каждый раз новый голос"),
}


class SileroEngine(Engine):
    name = "silero"
    title = "Silero (локальная модель)"

    def __init__(self, cfg, downloader) -> None:
        super().__init__(cfg, downloader)
        self._model = None
        self._model_lock = threading.Lock()
        self._load_lock = asyncio.Lock()

    def check(self) -> str | None:
        if not self.cfg.silero.enabled:
            return "disabled in config"
        for mod in ("torch", "numpy"):
            if importlib.util.find_spec(mod) is None:
                return f"python module {mod!r} is not installed"
        return None

    def voices(self) -> list[Voice]:
        return [Voice(self.name, k, n, d, ("ru",)) for k, (n, d) in SPEAKERS.items()]

    @property
    def model_path(self) -> Path:
        return self.cfg.models_dir / "silero" / f"{self.cfg.silero.model}.pt"

    async def prepare(self) -> None:
        await self._ensure_model()

    async def _ensure_model(self):
        if self._model is not None:
            return self._model
        async with self._load_lock:
            if self._model is None:
                url = self.cfg.silero.url.format(model=self.cfg.silero.model)
                await self.downloader.ensure(url, self.model_path, min_size=1 << 20)
                self._model = await asyncio.to_thread(self._load)
        return self._model

    def _load(self):
        import torch

        torch.set_num_threads(max(1, self.cfg.silero.threads))
        log.info("Loading Silero model %s", self.model_path)
        importer = torch.package.PackageImporter(str(self.model_path))
        model = importer.load_pickle("tts_models", "model")
        model.to(torch.device(self.cfg.silero.device))
        return model

    async def synthesize(
        self, text: str, voice: Voice, speed: float, lang: str, out_dir: Path
    ) -> Path:
        model = await self._ensure_model()
        text = transliterate_latin(text)
        return await asyncio.to_thread(self._synth, model, text, voice.id, out_dir)

    def _synth(self, model, text: str, speaker: str, out_dir: Path) -> Path:
        import numpy as np

        sr = self.cfg.silero.sample_rate
        parts = []
        silence = np.zeros(int(sr * 0.15), dtype=np.float32)
        with self._model_lock:
            for chunk in split_text(text, 800):
                audio = model.apply_tts(
                    text=chunk, speaker=speaker, sample_rate=sr, put_accent=True, put_yo=True
                )
                parts.append(audio.detach().cpu().numpy().astype(np.float32))
                parts.append(silence)
        if not parts:
            raise RuntimeError("nothing to say")
        pcm = (np.clip(np.concatenate(parts), -1.0, 1.0) * 32767).astype("<i2")
        path = self.new_path(out_dir, "wav")
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(pcm.tobytes())
        return path
