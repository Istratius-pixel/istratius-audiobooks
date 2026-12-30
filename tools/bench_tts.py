# -*- coding: utf-8 -*-
"""Замер Qwen3-TTS на этой машине: загрузка, RTF, VRAM, качество длительности."""
import os
import sys
import time
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np
import soundfile as sf
import torch

from core.tts_engine import TTSEngine, list_voices

MODEL_DIR = os.path.join(ROOT, "models", "Qwen3-TTS-12Hz-1.7B-Base")
VOICES_DIR = os.path.join(ROOT, "voices")
OUT = os.path.join(ROOT, "tests", "out")

TEXT = (
    "Взгляни на бодиграф. Девять геометрических фигур: квадраты, треугольники, ромбы. "
    "Это Центры. Они расположены примерно там, где находятся ключевые биологические структуры. "
    "В системе Дизайна Человека каждому Центру соответствует своя область."
)


def main():
    os.makedirs(OUT, exist_ok=True)
    voices = list_voices(VOICES_DIR)
    if not voices:
        print("no voices!")
        return 1
    v = voices[0]
    engine = TTSEngine(MODEL_DIR)
    t0 = time.time()
    engine.load(log=lambda s: print("[load]", s, flush=True))
    print(f"load_wall={time.time() - t0:.1f}s")
    t0 = time.time()
    prompt = engine.prepare_voice(v["ref_wav"], v["ref_text"])
    print(f"prompt={time.time() - t0:.2f}s")
    for i in range(3):
        t0 = time.time()
        wav, sr = engine.synthesize(TEXT, prompt)
        dt = time.time() - t0
        dur = len(wav) / sr
        peak = float(np.abs(wav).max())
        rms = float(np.sqrt(np.mean(wav ** 2)))
        out = os.path.join(OUT, f"bench_{i}.wav")
        sf.write(out, wav, sr)
        print(f"synth#{i}: dur={dur:.2f}s time={dt:.2f}s RTF={dt / dur:.2f} peak={peak:.2f} rms={rms:.3f} chars={len(TEXT)} -> {out}", flush=True)
    print("VRAM peak GB:", round(torch.cuda.max_memory_allocated() / 1e9, 2),
          "reserved GB:", round(torch.cuda.max_memory_reserved() / 1e9, 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
