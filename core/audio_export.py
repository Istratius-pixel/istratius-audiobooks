# -*- coding: utf-8 -*-
"""Сборка аудио: паузы, микширование с музыкой (ducking), MP3 и ID3-теги."""
import os
import subprocess
import tempfile

import numpy as np
import soundfile as sf

SR = 44100

# если рядом с программой есть папка ffmpeg (портативная сборка) — используем её
_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_FF_DIR = os.path.join(_ROOT_DIR, "ffmpeg")
if os.path.isdir(_FF_DIR) and _FF_DIR.lower() not in os.environ.get("PATH", "").lower():
    os.environ["PATH"] = _FF_DIR + os.pathsep + os.environ.get("PATH", "")


def log_silent(*a):
    pass


def trim_silence(wav, sr, thresh=0.004, pad_ms=35):
    """Обрезает тишину в начале/конце фрагмента, оставляя небольшие поля."""
    if wav.size == 0:
        return wav
    idx = np.where(np.abs(wav) > thresh)[0]
    if idx.size == 0:
        return wav
    pad = int(sr * pad_ms / 1000.0)
    a = max(0, int(idx[0]) - pad)
    b = min(len(wav), int(idx[-1]) + 1 + pad)
    return wav[a:b]


def normalize_voice(x, target_rms=0.09, peak_limit=0.94):
    x = np.asarray(x, dtype=np.float32)
    if x.size == 0:
        return x
    rms = float(np.sqrt(np.mean(np.square(x))))
    if rms < 1e-6:
        return x
    gain = target_rms / rms
    peak = float(np.abs(x).max())
    if peak > 0 and peak * gain > peak_limit:
        gain = peak_limit / peak
    return (x * gain).astype(np.float32)


def run_ffmpeg(args, **kw):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"] + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg error: {r.stderr[-500:]}")
    return r


def ffprobe_duration(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True,
    )
    try:
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def decode_to_wav(src_path, out_wav, sr=SR, channels=2):
    """Любой аудиофайл (mp3/wav/ogg/flac/m4a) -> WAV PCM16 нужного формата."""
    run_ffmpeg(["-i", src_path, "-ar", str(sr), "-ac", str(channels), "-c:a", "pcm_s16le", out_wav])
    return out_wav


def resample_voice_to_44k(voice_wav_path, out_wav_44k, tempo=1.0):
    """Ресемплинг в 44.1к моно + опциональное ускорение/замедление (atempo, без смены тона)."""
    args = ["-i", voice_wav_path]
    try:
        t = float(tempo)
    except Exception:
        t = 1.0
    if abs(t - 1.0) > 1e-3:
        t = max(0.5, min(2.0, t))
        args += ["-af", f"atempo={t:.4f}"]
    args += ["-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", out_wav_44k]
    run_ffmpeg(args)
    data, sr = sf.read(out_wav_44k, dtype="float32", always_2d=False)
    return np.asarray(data, dtype=np.float32).reshape(-1), sr


def read_wav_stereo(path):
    data, sr = sf.read(path, dtype="float32", always_2d=True)
    return np.asarray(data, dtype=np.float32), sr


def save_wav(path, data, sr=SR):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    sf.write(path, data, sr, subtype="PCM_16")


def _duck_envelope(voice_mono, sr, duck=True, block_ms=10):
    """Огибающая приглушения музыки: 1 в паузах, ~0.35 под голосом."""
    n = len(voice_mono)
    if not duck or n == 0:
        return np.ones(n, dtype=np.float32)
    blk = max(1, int(sr * block_ms / 1000.0))
    nb = (n + blk - 1) // blk
    v = np.zeros(nb * blk, dtype=np.float32)
    v[:n] = voice_mono[:n]
    rms = np.sqrt(np.mean(v.reshape(nb, blk) ** 2, axis=1))
    thr = max(1e-4, float(rms.max()) * 0.06)
    g = 1.0
    gains = np.empty(nb, dtype=np.float32)
    att = 0.35   # быстрая атака (приглушаем, когда голос пошёл)
    rel = 0.055  # медленное восстановление (в паузах)
    for i in range(nb):
        target = 0.35 if rms[i] > thr else 1.0
        a = att if target < g else rel
        g += a * (target - g)
        gains[i] = g
    # сгладим и растянем на сэмплы
    x_blocks = (np.arange(nb) + 0.5) * blk
    env = np.interp(np.arange(n), x_blocks, gains).astype(np.float32)
    return env


def mix_voice_with_music(voice_mono, music_loop, offset_sec, level=0.35, loop=True,
                         duck=True, first=False, last=False, sr=SR):
    """voice_mono (float 44.1k mono, нормированный) + музыка -> stereo float.

    music_loop: (N, 2) float или None; offset_sec — позиция в общем таймлайне книги.
    level: 0..1 громкость музыки (0.35 = по умолчанию, тихий фон).
    """
    n = len(voice_mono)
    voice_st = np.stack([voice_mono, voice_mono], axis=1).astype(np.float32)
    if music_loop is None or level <= 0 or n == 0:
        return voice_st
    loop_n = len(music_loop)
    if loop_n == 0:
        return voice_st
    start = int(round(offset_sec * sr))
    if loop:
        idx = (start + np.arange(n)) % loop_n
        mus = music_loop[idx].astype(np.float32)
    else:
        mus = np.zeros((n, 2), dtype=np.float32)
        if start < loop_n:
            m = min(n, loop_n - start)
            mus[:m] = music_loop[start:start + m]

    rms_m = float(np.sqrt(np.mean(np.square(music_loop))))
    if rms_m < 1e-6:
        return voice_st
    # при 100% музыка примерно на 5 дБ тише голоса, при 35% — сильно тише
    target_music_rms = 0.07 * float(np.clip(level, 0, 1.5)) / 1.0 * (0.35 / 0.35)
    scale = target_music_rms / rms_m

    env = _duck_envelope(voice_mono, sr, duck=duck)
    mus *= (env * scale)[:, None]

    if first:
        fi = min(n, int(2.5 * sr))
        if fi > 0:
            mus[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
    if last:
        fo = min(n, int(4.0 * sr))
        if fo > 0:
            mus[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]

    mix = voice_st + mus
    peak = float(np.abs(mix).max())
    if peak > 0.98:
        mix *= 0.98 / peak
    return mix.astype(np.float32)


def encode_mp3(stereo_float, mp3_path, sr=SR, bitrate="192k"):
    """Пишет stereo float -> WAV temp -> MP3 (libmp3lame) без метаданных."""
    tmp_wav = mp3_path + ".tmp.wav"
    save_wav(tmp_wav, stereo_float, sr)
    try:
        run_ffmpeg([
            "-i", tmp_wav, "-ar", str(sr), "-ac", "2",
            "-c:a", "libmp3lame", "-b:a", bitrate,
            "-map_metadata", "-1", "-write_id3v1", "0", "-id3v2_version", "0",
            mp3_path,
        ])
    finally:
        try:
            os.remove(tmp_wav)
        except OSError:
            pass
    return mp3_path


def tag_mp3(mp3_path, title="", artist="", album="", track=None, total=None,
            cover_path=None, chapters=None, comment=None):
    """Прописывает ID3v2.3: теги, обложку и (опционально) метки глав CHAP/CTOC."""
    from mutagen.id3 import (
        ID3, TIT2, TPE1, TALB, TRCK, TCON, COMM, TDRC, APIC, CHAP, CTOC,
    )

    tags = ID3()
    if title:
        tags.add(TIT2(encoding=3, text=title))
    if artist:
        tags.add(TPE1(encoding=3, text=artist))
    if album:
        tags.add(TALB(encoding=3, text=album))
    if track:
        tags.add(TRCK(encoding=3, text=(f"{track}/{total}" if total else str(track))))
    if comment:
        tags.add(COMM(encoding=3, lang="rus", desc="", text=comment))
    if cover_path and os.path.isfile(cover_path):
        ext = os.path.splitext(cover_path)[1].lower()
        mime = "image/png" if ext == ".png" else "image/jpeg"
        with open(cover_path, "rb") as f:
            tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=f.read()))
    if chapters:
        ids = []
        for i, (ch_title, start_ms, end_ms) in enumerate(chapters):
            eid = f"ch{i + 1}"
            ids.append(eid)
            tags.add(CHAP(
                element_id=eid, start_time=int(start_ms), end_time=int(end_ms),
                sub_frames=[TIT2(encoding=3, text=ch_title)],
            ))
        if ids:
            tags.add(CTOC(
                element_id="toc", flags=3, top_level=True,
                child_element_ids=ids, sub_frames=[TIT2(encoding=3, text="Главы")],
            ))
    tags.save(mp3_path, v2_version=3)
    return mp3_path


def concat_mp3(chapter_paths, out_path, list_dir):
    """Склеивает MP3-главы в один файл (без перекодирования)."""
    lst = os.path.join(list_dir, "concat_list.txt")
    with open(lst, "w", encoding="utf-8") as f:
        for p in chapter_paths:
            f.write("file '" + os.path.abspath(p).replace("'", "'\\''") + "'\n")
    run_ffmpeg([
        "-f", "concat", "-safe", "0", "-i", lst,
        "-map", "0:a", "-c", "copy", "-map_metadata", "-1",
        "-write_id3v1", "0", "-id3v2_version", "0", out_path,
    ])
    return out_path


def safe_filename(name, max_len=90):
    name = (name or "").strip()
    for ch in '\\/:*?"<>|\n\r\t':
        name = name.replace(ch, " ")
    name = " ".join(name.split())
    if len(name) > max_len:
        name = name[:max_len].rstrip()
    return name or "audiobook"


if __name__ == "__main__":
    # быстрый самотест: тон + эмбиент -> mp3 с тегами
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import music as music_mod
    tmp = tempfile.mkdtemp(prefix="abtest_")
    loop_wav = os.path.join(tmp, "loop.wav")
    music_mod.generate_ambient_loop(loop_wav, seed=1, loop_sec=16)
    m, msr = read_wav_stereo(loop_wav)
    t = np.arange(SR * 5, dtype=np.float32) / SR
    voice = (0.1 * np.sin(2 * np.pi * 220 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 1.5 * t))).astype(np.float32)
    voice = normalize_voice(voice)
    mix = mix_voice_with_music(voice, m, 0.0, level=0.35, duck=True, first=True, last=True, sr=SR)
    mp3 = os.path.join(tmp, "test.mp3")
    encode_mp3(mix, mp3, bitrate="192k")
    tag_mp3(mp3, title="Тест", artist="Автор", album="Книга", track=1, total=2,
            chapters=[("Глава 1", 0, 5000)])
    print("ok", mp3, os.path.getsize(mp3), "dur", round(ffprobe_duration(mp3), 2))
