# -*- coding: utf-8 -*-
"""Конвейер: книга -> синтез глав (Qwen3-TTS) -> микширование музыки -> MP3."""
import hashlib
import json
import os
import shutil
import time

import numpy as np
import soundfile as sf

from . import audio_export as ax
from . import music as music_mod
from . import pronunciation as pron_mod
from . import stress as stress_mod
from .text_extract import extract_book
from .text_prep import make_chunks


class Cancelled(Exception):
    pass


# сколько фрагментов озвучивать за один вызов генерации (батч ускоряет в ~3 раза;
# 4 — безопасно по видеопамяти на 12 ГБ, можно поменять в config.json ключом batch_size)
BATCH_SIZE = 4


def _load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _voice_fingerprint(voice_id):
    """Отпечаток референса голоса: при замене записи старый кэш не используется."""
    vd = os.path.join(_ROOT, "voices")
    parts = []
    for fn in (f"{voice_id}_ref.wav", f"{voice_id}_ref.txt"):
        try:
            st = os.stat(os.path.join(vd, fn))
            parts.append(f"{st.st_size}:{st.st_mtime_ns}")
        except OSError:
            parts.append("-")
    return ",".join(parts)


def book_cache_key(book_path, voice_id):
    st = os.stat(book_path)
    raw = (f"{os.path.abspath(book_path)}|{st.st_size}|{st.st_mtime_ns}|{voice_id}"
           f"|{_voice_fingerprint(voice_id)}|base-v8")
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]


def _wait_if_paused(cancel_event, pause_event):
    while pause_event is not None and pause_event.is_set():
        if cancel_event is not None and cancel_event.is_set():
            raise Cancelled()
        time.sleep(0.15)
    if cancel_event is not None and cancel_event.is_set():
        raise Cancelled()


def prepare_music(music_cfg, work_dir, log=print):
    """Возвращает (music_array_stereo_44k или None, loop: bool)."""
    cfg = music_cfg or {}
    mode = cfg.get("mode", "none")
    if mode == "none":
        return None, True
    if mode == "generate":
        seed = cfg.get("seed")
        if seed in (None, "", "auto"):
            seed = int(time.time()) & 0x7FFFFFFF
        seed = int(seed)
        loop_wav = os.path.join(work_dir, f"music_generated_{seed}.wav")
        if not (os.path.isfile(loop_wav) and os.path.getsize(loop_wav) > 10000):
            log(f"Генерирую эмбиент-фон (seed={seed})…")
            music_mod.generate_ambient_loop(loop_wav, seed=seed, loop_sec=64.0)
        arr, sr = ax.read_wav_stereo(loop_wav)
        if sr != ax.SR:
            tmp = loop_wav + ".44k.wav"
            ax.decode_to_wav(loop_wav, tmp, sr=ax.SR, channels=2)
            arr, sr = ax.read_wav_stereo(tmp)
        return arr, True
    if mode == "file":
        src = cfg.get("file")
        if not src or not os.path.isfile(src):
            raise ValueError("Файл фоновой музыки не найден")
        dec = os.path.join(work_dir, "music_custom.wav")
        meta_p = dec + ".json"
        key = [os.path.abspath(src), os.path.getsize(src), int(os.path.getmtime(src))]
        if not (os.path.isfile(dec) and os.path.getsize(dec) > 1000 and _load_json(meta_p) == key):
            log("Декодирую фоновую музыку…")
            ax.decode_to_wav(src, dec, sr=ax.SR, channels=2)
            _save_json(meta_p, key)
        arr, sr = ax.read_wav_stereo(dec)
        return arr, bool(cfg.get("loop", True))
    raise ValueError(f"Неизвестный режим музыки: {mode}")


def build_audiobook(book_path, output_dir, work_dir, voice, engine,
                    music_cfg=None, bitrate="192k", make_combined=True,
                    selected_chapters=None, log=print, progress=None,
                    cancel_event=None, pause_event=None, tempo=1.0):
    """Полный конвейер. Возвращает dict с результатами."""
    progress = progress or (lambda stage, **kw: None)
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)

    progress("extract")
    book = extract_book(book_path, os.path.join(work_dir, "extract"))
    log(f"Книга: «{book.title}»" + (f" — {book.author}" if book.author else "") +
        f", глав: {len(book.chapters)}")
    if selected_chapters is None:
        selected = list(range(len(book.chapters)))
    else:
        selected = [i for i in selected_chapters if 0 <= i < len(book.chapters)]
    if not selected:
        raise ValueError("Не выбрано ни одной главы")

    chunks_dir = os.path.join(work_dir, "chunks")
    chapters_dir = os.path.join(work_dir, "chapters")
    os.makedirs(chunks_dir, exist_ok=True)
    os.makedirs(chapters_dir, exist_ok=True)
    state_path = os.path.join(work_dir, "state.json")
    state = _load_json(state_path) or {}
    book_key = book_cache_key(book_path, voice["id"])
    if state.get("book_key") != book_key:
        # другая книга/голос/редакция — старые фрагменты не подходят
        shutil.rmtree(chunks_dir, ignore_errors=True)
        shutil.rmtree(chapters_dir, ignore_errors=True)
        os.makedirs(chunks_dir, exist_ok=True)
        os.makedirs(chapters_dir, exist_ok=True)
        state = {"book_key": book_key, "book": os.path.abspath(book_path),
                 "voice": voice["id"], "chapters": {}}
        _save_json(state_path, state)
    state.setdefault("chapters", {})

    total_chapters = len(selected)

    # ---------------- 1. Синтез речи по фрагментам ----------------
    progress("load_model")
    engine.load(log=log)
    prompt = None
    chapter_audio = {}   # ci -> (wav_path 24k моно, длительность сек)
    batch_size = max(1, int(state.get("batch_size") or BATCH_SIZE))
    if getattr(engine, "device", "cuda:0") == "cpu":
        batch_size = 1              # на CPU батч не нужен и съедает память

    def assemble_chapter(job):
        ci_ = job["ci"]
        ch_ = job["ch"]
        chunks_ = job["chunks"]
        chunk_paths_ = job["chunk_paths"]
        st_ = job["st"]
        parts_ = []
        sr_ch_ = None
        for k_, chk_ in enumerate(chunks_):
            w_, sr_ = sf.read(chunk_paths_[k_], dtype="float32", always_2d=False)
            w_ = np.asarray(w_, dtype=np.float32).reshape(-1)
            sr_ch_ = sr_ch_ or int(sr_)
            parts_.append(w_)
            if chk_.pause_after > 0:
                parts_.append(np.zeros(int(round(chk_.pause_after * sr_ch_)), dtype=np.float32))
        chapter_wav_ = np.concatenate(parts_).astype(np.float32) if parts_ else np.zeros(1, dtype=np.float32)
        ch_path_ = os.path.join(chapters_dir, f"voice_{ci_:03d}.wav")
        sf.write(ch_path_, chapter_wav_, sr_ch_ or 24000, subtype="PCM_16")
        dur_ = len(chapter_wav_) / float(sr_ch_ or 24000)
        chapter_audio[ci_] = (ch_path_, dur_)
        st_["done"] = True
        st_["duration"] = dur_
        _save_json(state_path, state)
        for cp_ in chunk_paths_:
            try:
                os.remove(cp_)
            except OSError:
                pass
        log(f"Глава {job['pos'] + 1}/{total_chapters} озвучена: «{ch_.title}» ({dur_ / 60:.1f} мин)")

    # собираем главы: готовые берём из кэша, остальные ставим в общий список фрагментов
    jobs = []
    tasks = []
    for pos, ci in enumerate(selected):
        ch = book.chapters[ci]
        chunks = make_chunks(ch.text)
        if not chunks:
            log(f"Глава «{ch.title}»: нет текста для озвучки — пропускаю")
            continue
        st = state["chapters"].setdefault(str(ci), {})
        st["title"] = ch.title
        st["total"] = len(chunks)
        ch_path = os.path.join(chapters_dir, f"voice_{ci:03d}.wav")
        if st.get("done") and os.path.isfile(ch_path) and os.path.getsize(ch_path) > 1000:
            try:
                si = sf.info(ch_path)
                dur_cached = si.frames / float(si.samplerate)
                if abs(dur_cached - float(st.get("duration", dur_cached))) < 1.0:
                    chapter_audio[ci] = (ch_path, dur_cached)
                    log(f"Глава {pos + 1}/{total_chapters} уже озвучена — беру из кэша")
                    continue
            except Exception:
                pass
        chunk_paths = [os.path.join(chunks_dir, f"c{ci:03d}_{k:04d}.wav") for k in range(len(chunks))]
        missing = [k for k in range(len(chunks))
                   if not (os.path.isfile(chunk_paths[k]) and os.path.getsize(chunk_paths[k]) > 500)]
        job = {"ci": ci, "pos": pos, "ch": ch, "chunks": chunks,
               "chunk_paths": chunk_paths, "st": st, "pending": len(missing)}
        jidx = len(jobs)
        jobs.append(job)
        for k in missing:
            tasks.append((jidx, k))

    work_total = sum(len(j["chunks"]) for j in jobs)
    done_in_jobs = work_total - len(tasks)
    # главы, у которых все фрагменты уже на диске, но сборка не была завершена
    for job in list(jobs):
        if job["pending"] == 0:
            assemble_chapter(job)
            done_in_jobs += len(job["chunks"])

    done_tasks = 0
    idx = 0
    while idx < len(tasks):
        _wait_if_paused(cancel_event, pause_event)
        batch = tasks[idx: idx + batch_size]
        j0, k0 = batch[0]
        job0 = jobs[j0]
        pct = (done_in_jobs + done_tasks) / max(1, work_total) * 85.0
        progress(
            "synth", chapter_pos=job0["pos"], chapters_total=total_chapters,
            chapter_title=job0["ch"].title, chunk=k0 + 1,
            chunks_total=len(job0["chunks"]), cached=False, percent=pct,
        )
        if prompt is None:
            prompt = engine.prepare_voice(voice["ref_wav"], voice["ref_text"])
        texts = [stress_mod.apply_overrides(jobs[j]["chunks"][k].text, voice_id=voice["id"]) for j, k in batch]
        results = engine.synthesize_batch(texts, prompt)
        finished = set()
        for bi, ((j, k), (wav, sr)) in enumerate(zip(batch, results)):
            job = jobs[j]
            chunk_text = job["chunks"][k].text
            targets = pron_mod.targets_in(chunk_text) if pron_mod.available() else []
            if targets and not pron_mod.check(wav, sr, chunk_text):
                ok = False
                for _attempt in range(8):
                    try:
                        w2, s2 = engine.synthesize(texts[bi], prompt)
                    except Exception:
                        break
                    wav, sr = w2, s2
                    if pron_mod.check(wav, sr, chunk_text):
                        ok = True
                        break
                log(f"Проверка ударений ({', '.join(targets)}): {'ок' if ok else 'не удалось'}")
            wav = ax.trim_silence(wav, sr)
            pk = float(np.abs(wav).max()) if wav.size else 0.0
            if pk > 0.9:
                wav = (wav * (0.9 / pk)).astype(np.float32)
            sf.write(job["chunk_paths"][k], wav.astype(np.float32), sr, subtype="PCM_16")
            job["pending"] -= 1
            job["st"]["chunks_done"] = int(job["st"].get("chunks_done", 0)) + 1
            done_tasks += 1
            if job["pending"] == 0:
                finished.add(j)
        _save_json(state_path, state)
        for j in sorted(finished):
            assemble_chapter(jobs[j])
        idx += len(batch)

    if not tasks:
        progress("synth", percent=85.0)

    # ---------------- 2. Музыка, микширование, MP3 ----------------
    progress("music")
    music_arr, music_loop = prepare_music(music_cfg, work_dir, log=log)
    level = 0.35
    duck = True
    if music_cfg:
        try:
            level = float(music_cfg.get("volume", 35)) / 100.0
        except Exception:
            level = 0.35
        duck = bool(music_cfg.get("duck", True))

    book_dir = os.path.join(output_dir, ax.safe_filename(book.title))
    os.makedirs(book_dir, exist_ok=True)
    chapter_outputs = []
    offset = 0.0

    for pos, ci in enumerate(selected):
        _wait_if_paused(cancel_event, pause_event)
        if ci not in chapter_audio:
            continue
        ch = book.chapters[ci]
        voice_wav_path, _dur = chapter_audio[ci]
        title = (ch.title or "").strip() or f"Глава {pos + 1}"
        frac = pos / max(1, total_chapters)
        progress("mix", chapter_pos=pos, chapters_total=total_chapters,
                 chapter_title=title, percent=85.0 + frac * 14.0)
        tmp44 = os.path.join(work_dir, "tmp_voice44.wav")
        mono44, sr = ax.resample_voice_to_44k(voice_wav_path, tmp44, tempo=tempo)
        mono44 = ax.normalize_voice(mono44, target_rms=0.09)
        mix = ax.mix_voice_with_music(
            mono44, music_arr, offset, level=level, loop=music_loop, duck=duck,
            first=(pos == 0), last=(pos == total_chapters - 1), sr=ax.SR,
        )
        dur_actual = len(mix) / float(ax.SR)
        fname = f"{len(chapter_outputs) + 1:02d} - {ax.safe_filename(title, 80)}.mp3"
        out_mp3 = os.path.join(book_dir, fname)
        ax.encode_mp3(mix, out_mp3, bitrate=bitrate)
        ax.tag_mp3(
            out_mp3, title=title, artist=book.author, album=book.title,
            track=len(chapter_outputs) + 1, total=total_chapters,
            cover_path=book.cover_path, comment="Istratius Audiobooks",
        )
        chapter_outputs.append({
            "path": out_mp3, "title": title, "duration": dur_actual,
            "start": offset,
        })
        offset += dur_actual
        log(f"Готово: {fname} ({dur_actual / 60:.1f} мин)")

    if not chapter_outputs:
        raise RuntimeError("Ни одной главы не удалось озвучить")

    cover_out = None
    if book.cover_path and os.path.isfile(book.cover_path):
        ext = os.path.splitext(book.cover_path)[1] or ".jpg"
        cover_out = os.path.join(book_dir, "cover" + ext)
        try:
            shutil.copyfile(book.cover_path, cover_out)
        except Exception:
            cover_out = None

    combined_path = None
    if make_combined and len(chapter_outputs) > 1:
        _wait_if_paused(cancel_event, pause_event)
        progress("combine", percent=99.5)
        combined_path = os.path.join(
            book_dir, ax.safe_filename(book.title, 80) + " — полная книга.mp3"
        )
        log("Склеиваю полную книгу…")
        ax.concat_mp3([c["path"] for c in chapter_outputs], combined_path, work_dir)
        chaps = [
            (c["title"], int(round(c["start"] * 1000)),
             int(round((c["start"] + c["duration"]) * 1000)))
            for c in chapter_outputs
        ]
        ax.tag_mp3(
            combined_path, title=book.title + " — полная книга",
            artist=book.author, album=book.title, cover_path=book.cover_path,
            chapters=chaps, comment="Istratius Audiobooks",
        )

    info = {
        "book": {"title": book.title, "author": book.author, "source": os.path.abspath(book_path)},
        "voice": {"id": voice["id"], "title": voice.get("title", voice["id"])},
        "music": {"mode": (music_cfg or {}).get("mode", "none"),
                  "volume": level, "duck": duck, "loop": music_loop},
        "bitrate": bitrate,
        "studio": "Istratius Audiobooks",
        "output_dir": book_dir,
        "combined": combined_path,
        "chapters": [
            {"title": c["title"], "file": os.path.basename(c["path"]),
             "duration": c["duration"], "start": c["start"]}
            for c in chapter_outputs
        ],
    }
    _save_json(os.path.join(book_dir, "book_info.json"), info)
    progress("done", percent=100.0, result=info)
    return info
