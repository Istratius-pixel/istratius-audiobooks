# -*- coding: utf-8 -*-
"""Демо-голоса для выбора: VoiceDesign создаёт 3 референса, Base клонирует их.

Запуск:
  python tools/make_voice_demo.py design   # только референсы (VoiceDesign)
  python tools/make_voice_demo.py clone    # демо-озвучка отрывка (Base)
"""
import gc
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np
import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel

MODELS = os.path.join(ROOT, "models")
VOICES_DIR = os.path.join(ROOT, "voices")
DEMO_DIR = os.path.join(ROOT, "demo")
DESIGN_DIR = os.path.join(MODELS, "Qwen3-TTS-12Hz-1.7B-VoiceDesign")
BASE_DIR = os.path.join(MODELS, "Qwen3-TTS-12Hz-1.7B-Base")

VOICE_DEFS = [
    {
        "id": "voice_1",
        "title": "Тёплый баритон",
        "instruct": (
            "A warm, deep male audiobook narrator voice in his forties, rich baritone timbre, "
            "calm unhurried pace, natural friendly intonation, clear Russian diction, "
            "subtle smile in the voice, cozy late-evening storytelling mood."
        ),
    },
    {
        "id": "voice_2",
        "title": "Живой рассказчик",
        "instruct": (
            "A lively, intelligent male narrator voice in his thirties, medium-low warm timbre, "
            "engaging conversational audiobook reading, expressive natural intonation, "
            "bright clear Russian pronunciation, relaxed but energetic pace."
        ),
    },
    {
        "id": "voice_3",
        "title": "Глубокий драматичный",
        "instruct": (
            "A resonant low-pitched mature male voice in his fifties, velvety slightly gravelly baritone, "
            "slow thoughtful narration, dramatic storyteller delivery, deep calm presence, measured pacing."
        ),
    },
]

REF_TEXT = (
    "Взгляни на бодиграф. Девять геометрических фигур: квадраты, треугольники, ромбы. "
    "Это Центры. Они расположены примерно там, где находятся ключевые биологические структуры человека."
)

DEMO_TEXT = (
    "Взгляни на бодиграф. Девять геометрических фигур: квадраты, треугольники, ромбы. "
    "Это Центры. Они расположены примерно там, где находятся ключевые биологические структуры. "
    "В системе Дизайна Человека каждому Центру соответствует своя область. "
    "С тысяча девятьсот восемьдесят седьмого года люди живут в новой конфигурации — "
    "с девятью Центрами вместо семи."
)


def log(*a):
    print(*a, flush=True)


def load_model(local_dir):
    last = None
    for attn in ("sdpa", None):
        try:
            kwargs = {}
            if attn:
                kwargs["attn_implementation"] = attn
            t0 = time.time()
            model = Qwen3TTSModel.from_pretrained(
                local_dir, device_map="cuda:0", dtype=torch.bfloat16, **kwargs
            )
            log(f"loaded {os.path.basename(local_dir)} attn={attn or 'default'} in {time.time()-t0:.1f}s")
            return model
        except Exception as e:
            last = e
            log(f"load with attn={attn} failed: {type(e).__name__}: {str(e)[:200]}")
            torch.cuda.empty_cache()
    raise last


def free_model(model):
    del model
    gc.collect()
    torch.cuda.empty_cache()


def stage_design():
    os.makedirs(VOICES_DIR, exist_ok=True)
    model = load_model(DESIGN_DIR)
    try:
        log("languages:", model.get_supported_languages())
    except Exception:
        pass
    for i, vdef in enumerate(VOICE_DEFS):
        vid = vdef["id"]
        ref_path = os.path.join(VOICES_DIR, f"{vid}_ref.wav")
        if os.path.exists(ref_path) and os.path.getsize(ref_path) > 10000 and "--force" not in sys.argv:
            log(f"skip {vid} (exists)")
            continue
        torch.manual_seed(1234 + i)
        t0 = time.time()
        try:
            wavs, sr = model.generate_voice_design(
                text=REF_TEXT, instruct=vdef["instruct"], language="Russian"
            )
        except Exception as e:
            log(f"design {vid} FAILED: {type(e).__name__}: {e}")
            continue
        wav = np.asarray(wavs[0], dtype=np.float32)
        dur = len(wav) / float(sr)
        sf.write(ref_path, wav, sr)
        with open(os.path.join(VOICES_DIR, f"{vid}_ref.txt"), "w", encoding="utf-8") as f:
            f.write(REF_TEXT)
        with open(os.path.join(VOICES_DIR, f"{vid}.json"), "w", encoding="utf-8") as f:
            json.dump({"id": vid, "title": vdef["title"], "instruct": vdef["instruct"], "sr": sr}, f, ensure_ascii=False, indent=1)
        log(f"design {vid} ({vdef['title']}): dur={dur:.2f}s sr={sr} peak={float(np.abs(wav).max()):.2f} time={time.time()-t0:.1f}s")
    log("VRAM peak GB:", round(torch.cuda.max_memory_allocated() / 1e9, 2))
    free_model(model)


def stage_clone():
    os.makedirs(DEMO_DIR, exist_ok=True)
    model = load_model(BASE_DIR)
    try:
        log("languages:", model.get_supported_languages())
    except Exception:
        pass
    for vdef in VOICE_DEFS:
        vid = vdef["id"]
        ref_path = os.path.join(VOICES_DIR, f"{vid}_ref.wav")
        if not os.path.exists(ref_path):
            log(f"no reference for {vid}, run design first")
            continue
        t0 = time.time()
        prompt = model.create_voice_clone_prompt(ref_audio=ref_path, ref_text=REF_TEXT)
        t1 = time.time()
        wavs, sr = model.generate_voice_clone(
            text=DEMO_TEXT,
            language="Russian",
            voice_clone_prompt=prompt,
            non_streaming_mode=True,
        )
        t2 = time.time()
        wav = np.asarray(wavs[0], dtype=np.float32)
        dur = len(wav) / float(sr)
        wav_path = os.path.join(DEMO_DIR, f"{vid}.wav")
        sf.write(wav_path, wav, sr)
        mp3_path = os.path.join(DEMO_DIR, f"{vid}_{vdef['title'].replace(' ', '_')}.mp3")
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", wav_path, "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "160k", mp3_path],
            check=True,
        )
        log(
            f"clone {vid} ({vdef['title']}): dur={dur:.2f}s synth={t2-t1:.1f}s "
            f"(RTF={(t2-t1)/max(dur,0.01):.2f}) prompt={t1-t0:.2f}s peak={float(np.abs(wav).max()):.2f} -> {mp3_path}"
        )
    log("VRAM peak GB:", round(torch.cuda.max_memory_allocated() / 1e9, 2))
    free_model(model)


if __name__ == "__main__":
    stage = sys.argv[1] if len(sys.argv) > 1 else "design"
    if stage == "design":
        stage_design()
    elif stage == "clone":
        stage_clone()
    else:
        print("usage: make_voice_demo.py design|clone")
