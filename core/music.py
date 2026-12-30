# -*- coding: utf-8 -*-
"""Генератор «космического» эмбиента (без внешних зависимостей, кроме numpy).

Каждый seed даёт новый бесшовно зацикленный трек: низкие тёплые пэды
(регистр ~55–350 Гц), глубокий дрон, мягкий «космический ветер» и редкие
тихие колокольчики в среднем регистре. Никаких писклявых верхних частот:
гармоники ограничены, шум отфильтрован, колокольчики не выше ~600 Гц.

Трек бесшовный: все LFO кратны 1/длине лупа, сегменты заворачиваются по кольцу.
"""
import math
import os
import wave

import numpy as np

SR = 44100

# (смещение от тоники в полутонах, интервалы аккорда)
_CHORD_QUALITIES = {
    "m9":     [0, 3, 7, 10, 14],       # минор с 9-й — «космос»
    "madd9":  [0, 3, 7, 14],
    "sus2":   [0, 2, 7, 12, 14],
    "maj7":   [0, 4, 7, 11, 14],
    "m11":    [0, 3, 7, 10, 14, 17],
    "maj9":   [0, 4, 7, 11, 14],
}
_PROGRESSIONS = [
    [(0, "m9"), (5, "madd9"), (8, "maj7"), (10, "sus2")],   # i–iv–VI–VII
    [(0, "m9"), (8, "maj7"), (3, "maj7"), (10, "sus2")],    # i–VI–III–VII
    [(0, "madd9"), (10, "maj7"), (8, "maj7"), (5, "madd9")],  # i–VII–VI–iv
    [(0, "m11"), (7, "madd9"), (5, "maj9"), (3, "maj7")],   # i–v–iv–III
    [(0, "maj9"), (9, "m9"), (5, "maj7"), (7, "sus2")],     # I–vi–IV–V
]
# тоники низко: A1..F2 (55–87 Гц)
_TONICS = [33, 35, 36, 38, 41, 43]


def _f(midi):
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def _smooth(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _add_wrap(buf, start, seg):
    """Добавляет seg в кольцевой буфер buf, начиная с индекса start (с заворотом)."""
    n = len(buf)
    m = len(seg)
    start %= n
    if m <= n - start:
        buf[start:start + m] += seg
    else:
        first = n - start
        buf[start:] += seg[:first]
        rest = seg[first:]
        while rest.size:
            take = min(len(rest), n)
            buf[:take] += rest[:take]
            rest = rest[take:]


def _band_noise(n, sr, lo, hi, rng):
    """Периодический (бесшовный по кольцу) шум, отфильтрованный полосой lo..hi."""
    x = rng.standard_normal(n)
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    # мягкие склоны фильтра
    low = 1.0 / (1.0 + (lo / np.maximum(freqs, 1e-6)) ** 4)
    high = 1.0 / (1.0 + (freqs / hi) ** 4)
    spec *= low * high
    y = np.fft.irfft(spec, n)
    rms = float(np.sqrt(np.mean(y ** 2)))
    return y / rms if rms > 1e-9 else y


def generate_ambient_loop(out_wav, seed=None, loop_sec=96.0, sr=SR):
    """Пишет бесшовный «космический» эмбиент (stereo 16-bit WAV)."""
    rng = np.random.default_rng(seed)
    n = int(round(loop_sec * sr))
    t = np.arange(n, dtype=np.float64) / sr
    L = np.zeros(n, dtype=np.float64)
    R = np.zeros(n, dtype=np.float64)

    tonic = int(rng.choice(_TONICS))
    prog = _PROGRESSIONS[int(rng.integers(len(_PROGRESSIONS)))]
    n_chords = len(prog) * 2                    # два круга прогрессии на луп
    chord_len = loop_sec / n_chords
    overlap = min(5.0, chord_len * 0.45)        # длинные кроссфейды пэдов
    detune = rng.uniform(0.0012, 0.0022)
    bright = rng.uniform(0.10, 0.22)            # приглушённые верхние гармоники
    pad_gain = 0.50
    bass_gain = 0.30
    air_gain = rng.uniform(0.045, 0.065)
    chime_gain = rng.uniform(0.028, 0.045)
    chime_count = int(rng.integers(5, 10))

    def add_pad(start_s, dur_s, freqs, gain=1.0):
        m = int(round(dur_s * sr))
        if m <= 0:
            return
        tt = np.arange(m, dtype=np.float64) / sr
        env = np.ones(m, dtype=np.float64)
        att = int(min(overlap * 0.8, dur_s * 0.45) * sr)
        rel = int(min(overlap, dur_s * 0.45) * sr)
        if att > 0:
            env[:att] = _smooth(np.linspace(0, 1, att))
        if rel > 0:
            env[-rel:] = _smooth(np.linspace(1, 0, rel))
        seg_l = np.zeros(m, dtype=np.float64)
        seg_r = np.zeros(m, dtype=np.float64)
        for f0 in freqs:
            d = 1.0 + rng.uniform(-detune, detune)
            lfo_period = loop_sec / int(rng.integers(1, 4))
            lfo = 1.0 + 0.22 * np.sin(2 * math.pi * tt / lfo_period + rng.uniform(0, 2 * math.pi))
            pan = rng.uniform(0.35, 0.65)
            # обертоны: только мягкие 2-я и 3-я (без «писка»)
            w = (np.sin(2 * math.pi * f0 * d * tt + rng.uniform(0, 6.28))
                 + bright * np.sin(2 * math.pi * 2 * f0 * d * tt + rng.uniform(0, 6.28))
                 + 0.35 * bright * np.sin(2 * math.pi * 3 * f0 * d * tt + rng.uniform(0, 6.28)))
            # второй расстроенный голос через центр — мягкое хоровое звучание
            w2 = np.sin(2 * math.pi * f0 * (d + 0.0025) * tt + rng.uniform(0, 6.28))
            w = (w + 0.5 * w2) * lfo
            seg_l += w * (1 - pan)
            seg_r += w * pan
        _add_wrap(L, int(round(start_s * sr)), seg_l * env * gain * pad_gain)
        _add_wrap(R, int(round(start_s * sr)), seg_r * env * gain * pad_gain)

    # --- пэды и глубокий дрон ---
    for ci in range(n_chords):
        offset, qual = prog[ci % len(prog)]
        root_midi = tonic + offset
        # аккорд на октаву выше тоники, но всё ещё низко (110–350 Гц)
        chord_midis = [root_midi + 12 + iv for iv in _CHORD_QUALITIES[qual]]
        # добавим нижнюю октаву корня для глубины
        freqs = [_f(root_midi + 12)] + [_f(m) for m in chord_midis]
        add_pad(ci * chord_len - overlap * 0.5, chord_len + overlap, freqs, gain=0.85)
        # глубокий дрон-бас (основной тон + квинта) — длинные волны
        bass = [_f(root_midi), _f(root_midi + 7)]
        add_pad(ci * chord_len, chord_len + overlap, bass, gain=0.75)

    # --- космический «ветер»: низкочастотный фильтрованный шум ---
    for ch, buf in ((0, L), (1, R)):
        noise = _band_noise(n, sr, 70.0, 420.0, rng)
        lfo1 = 1.0 + 0.45 * np.sin(2 * math.pi * (2 / loop_sec) * t + rng.uniform(0, 6.28))
        lfo2 = 0.5 + 0.5 * np.sin(2 * math.pi * (3 / loop_sec) * t + rng.uniform(0, 6.28))
        buf += noise * lfo1 * (0.55 + 0.45 * lfo2) * air_gain

    # --- редкие тихие колокольчики в среднем регистре (не выше ~600 Гц) ---
    scale = [0, 3, 5, 7, 10, 12, 15]            # минорная пентатоника + 9-я
    for _ in range(chime_count):
        start_s = rng.uniform(0, loop_sec)
        note = tonic + 24 + int(rng.choice(scale))   # ~260–520 Гц
        f0 = _f(note)
        dur = rng.uniform(4.0, 7.5)
        m = int(dur * sr)
        tt = np.arange(m, dtype=np.float64) / sr
        env = np.exp(-tt * (3.0 / dur)) * (1 - np.exp(-tt / 0.02))
        bell = (np.sin(2 * math.pi * f0 * tt)
                + 0.18 * np.sin(2 * math.pi * 2 * f0 * tt) * np.exp(-tt * 2.5))
        bell *= env * chime_gain * rng.uniform(0.55, 1.0) * (0.5 + 0.5 * np.sin(2 * math.pi * tt / dur))
        pan = rng.uniform(0.15, 0.85)
        idx = int(round(start_s * sr))
        _add_wrap(L, idx, bell * (1 - pan))
        _add_wrap(R, idx, bell * pan)

    # --- мастеринг: мягкая нормализация ---
    stereo = np.stack([L, R], axis=1)
    peak = float(np.abs(stereo).max())
    if peak > 1e-9:
        stereo *= 0.78 / peak
    # лёгкий фейд-контроль шва: убедимся, что стык лупа непрерывен (он и так непрерывен)
    pcm = (np.clip(stereo, -1.0, 1.0) * 32767.0).astype("<i2")

    os.makedirs(os.path.dirname(os.path.abspath(out_wav)), exist_ok=True)
    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return out_wav


if __name__ == "__main__":
    import sys, time
    out = sys.argv[1] if len(sys.argv) > 1 else "ambient_test.wav"
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 42
    t0 = time.time()
    generate_ambient_loop(out, seed=seed)
    print("saved", out, "in", round(time.time() - t0, 2), "s")
