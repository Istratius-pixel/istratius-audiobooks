import os, sys, glob, time, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from core.tts_engine import TTSEngine, list_voices
from core import pipeline
from core.audio_export import ffprobe_duration
from mutagen.id3 import ID3

pdf = sorted(glob.glob(r"D:/Книга Human Design/v3/output/*.pdf"))[0]
voice = list_voices(os.path.join(ROOT, "voices"))[0]
engine = TTSEngine(os.path.join(ROOT, "models", "Qwen3-TTS-12Hz-1.7B-Base"))
out_dir = os.path.join(ROOT, "tests", "out", "pdf_test")
work_dir = os.path.join(ROOT, "tests", "out", "pdf_cache")
shutil.rmtree(out_dir, ignore_errors=True); shutil.rmtree(work_dir, ignore_errors=True)
t0 = time.time()
info = pipeline.build_audiobook(
    book_path=pdf, output_dir=out_dir, work_dir=work_dir, voice=voice, engine=engine,
    music_cfg={"mode": "generate", "seed": 7, "volume": 35, "duck": True, "loop": True},
    bitrate="192k", make_combined=True, selected_chapters=[0],
    log=lambda s: print("[log]", s, flush=True), progress=lambda s, **k: None,
)
print("TOTAL", round(time.time() - t0, 1), "s")
for fn in sorted(os.listdir(info["output_dir"])):
    p = os.path.join(info["output_dir"], fn)
    if fn.endswith(".mp3"):
        t = ID3(p)
        print("MP3", fn, os.path.getsize(p), "dur", round(ffprobe_duration(p), 1),
              "APIC", len([k for k in t.keys() if k.startswith("APIC")]),
              "TIT2", str(t.get("TIT2")), "TPE1", str(t.get("TPE1")))
    else:
        print("FILE", fn, os.path.getsize(p))
