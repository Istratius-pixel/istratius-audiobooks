# -*- coding: utf-8 -*-
import os, sys, time, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from core.tts_engine import TTSEngine, list_voices
from core import pipeline
from core.audio_export import ffprobe_duration

book = os.path.join(ROOT, "tests", "mini_book.txt")
voice = list_voices(os.path.join(ROOT, "voices"))[0]
engine = TTSEngine(os.path.join(ROOT, "models", "Qwen3-TTS-12Hz-1.7B-Base"))
out_dir = os.path.join(ROOT, "tests", "out", "audiobooks")
work_dir = os.path.join(ROOT, "tests", "out", "cache")
shutil.rmtree(os.path.join(ROOT, "tests", "out"), ignore_errors=True)

last = [0]
def prog(stage, **kw):
    p = kw.get("percent", 0)
    if stage in ("synth", "mix", "combine", "done") and (p - last[0] >= 8 or stage != "synth"):
        last[0] = p
        print(f"[{stage}] {p:.0f}% " + " ".join(f"{k}={kw[k]}" for k in ("chapter_pos", "chapters_total", "chunk", "chunks_total", "chapter_title") if k in kw), flush=True)

t0 = time.time()
info = pipeline.build_audiobook(
    book_path=book, output_dir=out_dir, work_dir=work_dir,
    voice=voice, engine=engine,
    music_cfg={"mode": "generate", "seed": 42, "volume": 35, "duck": True, "loop": True},
    bitrate="128k", make_combined=True,
    log=lambda s: print("[log]", s, flush=True), progress=prog,
)
print("TOTAL_TIME", round(time.time() - t0, 1), "s")
print("OUTPUT_DIR", info["output_dir"])
files = []
for fn in sorted(os.listdir(info["output_dir"])):
    p = os.path.join(info["output_dir"], fn)
    d = ffprobe_duration(p) if fn.endswith(".mp3") else None
    print("  ", fn, os.path.getsize(p), ("dur=" + str(round(d, 2))) if d else "")
from mutagen.id3 import ID3
mp3s = [f for f in os.listdir(info["output_dir"]) if f.endswith(".mp3")]
for f in mp3s:
    t = ID3(os.path.join(info["output_dir"], f))
    print("TAGS", f[:40], "TIT2:", t.get("TIT2"), "| CHAP:", [k for k in t.keys() if k.startswith("CHAP")], "| APIC:", len([k for k in t.keys() if k.startswith("APIC")]))
# второй запуск — из кэша (без повторного синтеза)
t0 = time.time()
info2 = pipeline.build_audiobook(
    book_path=book, output_dir=out_dir, work_dir=work_dir,
    voice=voice, engine=engine,
    music_cfg={"mode": "generate", "seed": 42, "volume": 35, "duck": True, "loop": True},
    bitrate="128k", make_combined=True,
    log=lambda s: print("[log2]", s, flush=True), progress=lambda s, **k: None,
)
print("SECOND_RUN", round(time.time() - t0, 1), "s")
