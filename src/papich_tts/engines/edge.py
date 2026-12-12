"""Microsoft Edge online neural voices (free, no key)."""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

from .base import Engine, Voice, lang_of

log = logging.getLogger(__name__)


def _v(vid: str, name: str, desc: str, multi: bool = False) -> Voice:
    return Voice("edge", vid, name, desc, None if multi else (lang_of(vid),))


VOICES = [
    _v("ru-RU-DmitryNeural", "Дмитрий", "Русский, мужской"),
    _v("ru-RU-SvetlanaNeural", "Светлана", "Русский, женский"),
    _v("uk-UA-OstapNeural", "Остап", "Українська, чоловічий"),
    _v("uk-UA-PolinaNeural", "Поліна", "Українська, жіночий"),
    _v("kk-KZ-DauletNeural", "Даулет", "Қазақша"),
    _v("kk-KZ-AigulNeural", "Айгуль", "Қазақша"),
    _v("en-US-GuyNeural", "Guy", "English (US)"),
    _v("en-US-JennyNeural", "Jenny", "English (US)"),
    _v("en-GB-RyanNeural", "Ryan", "English (UK)"),
    _v("en-GB-SoniaNeural", "Sonia", "English (UK)"),
    _v("de-DE-ConradNeural", "Conrad", "Deutsch"),
    _v("de-DE-KatjaNeural", "Katja", "Deutsch"),
    _v("fr-FR-HenriNeural", "Henri", "Français"),
    _v("fr-FR-DeniseNeural", "Denise", "Français"),
    _v("es-ES-AlvaroNeural", "Álvaro", "Español"),
    _v("es-ES-ElviraNeural", "Elvira", "Español"),
    _v("it-IT-DiegoNeural", "Diego", "Italiano"),
    _v("pl-PL-MarekNeural", "Marek", "Polski"),
    _v("pl-PL-ZofiaNeural", "Zofia", "Polski"),
    _v("cs-CZ-AntoninNeural", "Antonín", "Čeština"),
    _v("pt-BR-AntonioNeural", "Antônio", "Português"),
    _v("tr-TR-AhmetNeural", "Ahmet", "Türkçe"),
    _v("uz-UZ-SardorNeural", "Sardor", "Oʻzbekcha"),
    _v("ka-GE-GiorgiNeural", "Giorgi", "ქართული"),
    _v("hy-AM-HaykNeural", "Hayk", "Հայերեն"),
    _v("az-AZ-BabekNeural", "Babək", "Azərbaycanca"),
    _v("ja-JP-KeitaNeural", "Keita", "日本語"),
    _v("ko-KR-InJoonNeural", "InJoon", "한국어"),
    _v("zh-CN-YunxiNeural", "Yunxi", "中文"),
    _v("en-US-AndrewMultilingualNeural", "Andrew (multi)", "Многоязычный", multi=True),
    _v("en-US-AvaMultilingualNeural", "Ava (multi)", "Многоязычный", multi=True),
]


class EdgeEngine(Engine):
    name = "edge"
    title = "Microsoft Edge"
    native_speed = True

    def __init__(self, cfg, downloader) -> None:
        super().__init__(cfg, downloader)
        self._voices = list(VOICES)

    def check(self) -> str | None:
        if not self.cfg.edge.enabled:
            return "disabled in config"
        if importlib.util.find_spec("edge_tts") is None:
            return "python module 'edge_tts' is not installed"
        return None

    def voices(self) -> list[Voice]:
        return self._voices

    async def prepare(self) -> None:
        """Extend the curated list with every voice the service currently offers."""
        if not self.cfg.edge.all_voices:
            return
        import edge_tts

        try:
            listed = await edge_tts.list_voices()
        except Exception as exc:
            log.warning("Could not list Edge voices: %s", exc)
            return
        known = {v.id for v in self._voices}
        extra = []
        for item in listed:
            vid = item.get("ShortName")
            if not vid or vid in known:
                continue
            name = vid.split("-", 2)[-1].removesuffix("Neural")
            multi = "Multilingual" in vid
            gender = item.get("Gender", "")
            extra.append(_v(vid, name, f"{item.get('Locale', '')} {gender}".strip(), multi))
        self._voices = self._voices + sorted(extra, key=lambda v: v.id)
        log.info("Edge: %d voices available", len(self._voices))

    async def synthesize(
        self, text: str, voice: Voice, speed: float, lang: str, out_dir: Path
    ) -> Path:
        import edge_tts

        pct = int(round((max(0.5, min(speed, 3.0)) - 1.0) * 100))
        path = self.new_path(out_dir, "mp3")
        await edge_tts.Communicate(text, voice.id, rate=f"{pct:+d}%").save(str(path))
        return path
