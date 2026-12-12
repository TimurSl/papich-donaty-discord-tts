"""Notification sounds: bundled (synthesized, so no copyrighted audio is shipped) and uploaded."""

from __future__ import annotations

import math
import random
import struct
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

SAMPLE_RATE = 48000

# chosen-sound sentinels stored in UserSettings.sounds
RANDOM = "random"
NONE = "none"


@dataclass(frozen=True)
class SoundChoice:
    name: str
    path: Path
    builtin: bool = False


def _render(path: Path, seconds: float, painter: Callable[[list[float], int], None]) -> Path:
    total = int(seconds * SAMPLE_RATE)
    buf = [0.0] * total
    painter(buf, total)
    peak = max(abs(v) for v in buf) or 1.0
    scale = 0.85 / peak
    fade = int(0.05 * SAMPLE_RATE)
    frames = bytearray()
    for i, v in enumerate(buf):
        if i > total - fade:
            v *= (total - i) / fade
        s = int(max(-1.0, min(1.0, v * scale)) * 32767)
        frames += struct.pack("<hh", s, s)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(bytes(frames))
    return path


def _tone(
    buf: list[float],
    total: int,
    freq: float,
    start: float,
    length: float,
    gain: float,
    partials=((1.0, 1.0, 4.0), (2.0, 0.45, 6.0), (3.0, 0.2, 9.0), (4.2, 0.08, 12.0)),
    vibrato: float = 0.0,
) -> None:
    s0 = int(start * SAMPLE_RATE)
    for i in range(int(length * SAMPLE_RATE)):
        idx = s0 + i
        if idx >= total:
            break
        t = i / SAMPLE_RATE
        attack = min(1.0, t / 0.004)
        f = freq * (1 + vibrato * math.sin(2 * math.pi * 5.5 * t))
        value = 0.0
        for mult, amp, decay in partials:
            value += amp * math.exp(-decay * t) * math.sin(2 * math.pi * f * mult * t)
        buf[idx] += gain * attack * value


def _coin(buf, total):
    for freq, start, length in ((1046.5, 0.0, 0.5), (1318.5, 0.09, 0.5), (1568.0, 0.18, 0.6), (2093.0, 0.30, 1.3)):
        _tone(buf, total, freq, start, length, 0.35)
    _tone(buf, total, 523.25, 0.30, 1.3, 0.18)


def _bell(buf, total):
    bell = ((1.0, 1.0, 1.6), (2.76, 0.5, 2.5), (5.4, 0.25, 4.0), (8.9, 0.1, 6.0))
    _tone(buf, total, 880.0, 0.0, 2.0, 0.5, bell)
    _tone(buf, total, 1318.5, 0.25, 1.75, 0.35, bell)


def _fanfare(buf, total):
    brass = tuple((float(k), 1.0 / k, 2.0 + k * 0.8) for k in range(1, 8))
    seq = ((523.25, 0.0, 0.16), (523.25, 0.17, 0.16), (523.25, 0.34, 0.16), (659.25, 0.52, 0.3), (783.99, 0.84, 0.9))
    for freq, start, length in seq:
        _tone(buf, total, freq, start, length, 0.3, brass, vibrato=0.004)


def _blip(buf, total):
    for freq, start in ((1567.98, 0.0), (2349.32, 0.11)):
        _tone(buf, total, freq, start, 0.35, 0.4, ((1.0, 1.0, 14.0), (2.0, 0.3, 20.0)))


def _levelup(buf, total):
    notes = (392.0, 523.25, 659.25, 783.99, 1046.5, 1318.5)
    for i, freq in enumerate(notes):
        _tone(buf, total, freq, i * 0.07, 0.5 if i < len(notes) - 1 else 1.0, 0.3,
              ((1.0, 1.0, 5.0), (3.0, 0.3, 8.0), (5.0, 0.15, 10.0)))


#: name -> (display name, duration, painter)
BUILTINS: dict[str, tuple[str, float, Callable]] = {
    "coin": ("Монетка (донат)", 1.6, _coin),
    "bell": ("Колокольчик", 2.0, _bell),
    "fanfare": ("Фанфары", 1.8, _fanfare),
    "blip": ("Блип", 0.5, _blip),
    "levelup": ("Левел-ап", 1.4, _levelup),
}


def builtin_path(sounds_dir: Path, name: str) -> Path:
    path = sounds_dir / "builtin" / f"{name}.wav"
    if not path.exists():
        _, seconds, painter = BUILTINS[name]
        _render(path, seconds, painter)
    return path


def ensure_builtins(sounds_dir: Path) -> None:
    for name in BUILTINS:
        builtin_path(sounds_dir, name)


def generate_chime(path: Path) -> Path:
    """The default "coin / donation" sound written to ``path``."""
    return _render(path, 1.6, _coin)


def sound_pool(sounds_dir: Path, uploaded: list[tuple[str, str]], include_builtin: bool) -> list[SoundChoice]:
    """All sounds a guild can use. Built-ins are always used when nothing is uploaded."""
    pool = [SoundChoice(name, Path(path)) for name, path in uploaded if Path(path).exists()]
    if include_builtin or not pool:
        taken = {s.name.lower() for s in pool}
        pool += [
            SoundChoice(name, builtin_path(sounds_dir, name), builtin=True)
            for name in BUILTINS
            if name not in taken
        ]
    return pool


def pick_sound(pool: list[SoundChoice], choice: str | None, rng: random.Random | None = None) -> SoundChoice | None:
    """User's chosen sound, ``None`` for "none", random when unset/unknown."""
    if choice == NONE or not pool:
        return None
    if choice and choice != RANDOM:
        for s in pool:
            if s.name.lower() == choice.lower():
                return s
    return (rng or random).choice(pool)
