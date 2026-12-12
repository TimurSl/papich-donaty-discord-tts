"""Piper — fast local neural TTS. Russian voices: irina, denis, dmitri, ruslan.

Voices are downloaded automatically from the rhasspy/piper-voices repository.
Uses the ``piper`` Python package when importable (model stays in memory),
otherwise the ``piper`` command line program.
"""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import shutil
import threading
import wave
from pathlib import Path

from .base import Engine, Voice, lang_of

log = logging.getLogger(__name__)

KNOWN = {
    "ru_RU-irina-medium": ("Ирина", "Женский"),
    "ru_RU-denis-medium": ("Денис", "Мужской"),
    "ru_RU-dmitri-medium": ("Дмитрий", "Мужской"),
    "ru_RU-ruslan-medium": ("Руслан", "Мужской"),
    "uk_UA-ukrainian_tts-medium": ("Український", "Українська"),
    "uk_UA-lada-x_low": ("Лада", "Українська"),
    "en_US-lessac-medium": ("Lessac", "English (US)"),
    "en_US-ryan-medium": ("Ryan", "English (US)"),
    "en_GB-alan-medium": ("Alan", "English (UK)"),
    "de_DE-thorsten-medium": ("Thorsten", "Deutsch"),
    "pl_PL-gosia-medium": ("Gosia", "Polski"),
    "kk_KZ-issai-high": ("Issai", "Қазақша"),
}


def voice_url(base_url: str, voice_id: str) -> str:
    """``ru_RU-irina-medium`` -> ``{base}/ru/ru_RU/irina/medium/ru_RU-irina-medium.onnx``"""
    locale, name, quality = voice_id.split("-", 2)
    lang = locale.split("_", 1)[0]
    return f"{base_url.rstrip('/')}/{lang}/{locale}/{name}/{quality}/{voice_id}.onnx"


class PiperEngine(Engine):
    name = "piper"
    title = "Piper (локальная модель)"
    native_speed = True

    def __init__(self, cfg, downloader) -> None:
        super().__init__(cfg, downloader)
        self._loaded: dict[str, object] = {}
        self._lock = threading.Lock()
        self._has_module = importlib.util.find_spec("piper") is not None

    def check(self) -> str | None:
        if not self.cfg.piper.enabled:
            return "disabled in config"
        if not self._has_module and shutil.which(self.cfg.piper.binary) is None:
            return "neither the piper python module nor the piper binary is available"
        return None

    def voices(self) -> list[Voice]:
        out = []
        for vid in self.cfg.piper.voices:
            name, desc = KNOWN.get(vid, (vid, "Piper"))
            out.append(Voice(self.name, vid, name, desc, (lang_of(vid.split("-", 1)[0]),)))
        return out

    def _paths(self, voice_id: str) -> tuple[Path, Path]:
        d = self.cfg.models_dir / "piper"
        return d / f"{voice_id}.onnx", d / f"{voice_id}.onnx.json"

    async def ensure_voice(self, voice_id: str) -> tuple[Path, Path]:
        model, config = self._paths(voice_id)
        url = voice_url(self.cfg.piper.base_url, voice_id)
        await self.downloader.ensure(url + ".json", config)
        await self.downloader.ensure(url, model, min_size=1 << 20)
        return model, config

    async def prepare(self) -> None:
        for v in self.voices():
            try:
                await self.ensure_voice(v.id)
            except Exception:
                log.exception("Failed to download Piper voice %s", v.id)

    async def synthesize(
        self, text: str, voice: Voice, speed: float, lang: str, out_dir: Path
    ) -> Path:
        model, config = await self.ensure_voice(voice.id)
        path = self.new_path(out_dir, "wav")
        length_scale = 1.0 / max(0.25, speed)
        if self._has_module:
            await asyncio.to_thread(self._synth_module, model, config, text, length_scale, path)
        else:
            await self._synth_cli(model, config, text, length_scale, path)
        return path

    def _synth_module(self, model: Path, config: Path, text: str, length_scale: float, path: Path):
        from piper import PiperVoice  # type: ignore

        with self._lock:
            pv = self._loaded.get(str(model))
            if pv is None:
                pv = self._loaded[str(model)] = PiperVoice.load(str(model), config_path=str(config))
            with wave.open(str(path), "wb") as wav:
                if hasattr(pv, "synthesize_wav"):  # piper-tts >= 1.3
                    from piper import SynthesisConfig  # type: ignore

                    pv.synthesize_wav(text, wav, syn_config=SynthesisConfig(length_scale=length_scale))
                else:  # piper-tts 1.2
                    pv.synthesize(text, wav, length_scale=length_scale)

    async def _synth_cli(self, model: Path, config: Path, text: str, length_scale: float, path: Path):
        proc = await asyncio.create_subprocess_exec(
            self.cfg.piper.binary,
            "--model", str(model),
            "--config", str(config),
            "--output_file", str(path),
            "--length_scale", f"{length_scale:.3f}",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, err = await proc.communicate(text.replace("\n", " ").encode() + b"\n")
        if proc.returncode != 0 or not path.exists():
            raise RuntimeError(f"piper failed ({proc.returncode}): {err.decode(errors='replace')[-300:]}")
