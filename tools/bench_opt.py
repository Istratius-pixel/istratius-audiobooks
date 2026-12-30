# -*- coding: utf-8 -*-
"""Бенчмарк вариантов генерации Qwen3-TTS: батч, non_streaming_mode."""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import numpy as np
import torch
from core.tts_engine import TTSEngine, list_voices

MODEL_DIR = os.path.join(ROOT, "models", "Qwen3-TTS-12Hz-1.7B-Base")

CHUNKS = [
    "Александр Петрович проснулся рано, когда солнце только начинало подниматься над крышами домов. Он налил чашку крепкого чая и сел у окна.",
    "За окном шёл лёгкий снег, и город казался тихим и чистым. Сегодня хороший день, чтобы начать новую книгу, подумал он и улыбнулся.",
    "В две тысячи двадцать четвёртом году он прочитал более сорока произведений, и это стало его привычкой. Потом он посмотрел на часы — было семь часов тридцать минут утра.",
    "Дорога до работы занимала у Александра Петровича ровно сорок минут. Он всегда ездил на метро, потому что любил читать в вагоне.",
]


def run(model, prompt, texts, nsm):
    t0 = time.time()
    if isinstance(texts, str):
        wavs, sr = model.generate_voice_clone(text=texts, language="Russian", voice_clone_prompt=prompt, non_streaming_mode=nsm)
    else:
        wavs, sr = model.generate_voice_clone(text=texts, language=["Russian"] * len(texts), voice_clone_prompt=prompt, non_streaming_mode=nsm)
    dt = time.time() - t0
    durs = [len(w) / float(sr) for w in wavs]
    return dt, durs


def main():
    v = list_voices(os.path.join(ROOT, "voices"))[0]
    eng = TTSEngine(MODEL_DIR)
    eng.load(log=lambda s: print("[load]", s, flush=True))
    prompt = eng.prepare_voice(v["ref_wav"], v["ref_text"])
    m = eng.model

    for nsm in (True, False):
        dt, durs = run(m, prompt, CHUNKS[0], nsm)
        print(f"single nsm={nsm}: audio={durs[0]:.1f}s time={dt:.1f}s RTF={dt/durs[0]:.2f}", flush=True)

    for nsm in (True,):
        for bs in (2, 4):
            dt, durs = run(m, prompt, CHUNKS[:bs], nsm)
            print(f"batch={bs} nsm={nsm}: audio={sum(durs):.1f}s time={dt:.1f}s RTF={dt/sum(durs):.2f} per_item={[round(d,1) for d in durs]}", flush=True)
    print("VRAM peak GB:", round(torch.cuda.max_memory_allocated() / 1e9, 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
