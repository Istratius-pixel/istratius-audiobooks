# -*- coding: utf-8 -*-
"""Обёртка над Qwen3-TTS 1.7B-Base: загрузка модели и клонирование голоса."""
import gc
import json
import os
import time

import numpy as np


def list_voices(voices_dir):
    """Список голосов из папки voices: voice_X.json + voice_X_ref.wav/.txt."""
    voices = []
    if not os.path.isdir(voices_dir):
        return voices
    for fn in sorted(os.listdir(voices_dir)):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(voices_dir, fn), "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            continue
        vid = meta.get("id") or os.path.splitext(fn)[0]
        ref_wav = os.path.join(voices_dir, f"{vid}_ref.wav")
        ref_txt = os.path.join(voices_dir, f"{vid}_ref.txt")
        if not (os.path.isfile(ref_wav) and os.path.isfile(ref_txt)):
            continue
        try:
            with open(ref_txt, "r", encoding="utf-8") as f:
                ref_text = f.read().strip()
        except Exception:
            continue
        if not ref_text:
            continue
        demo = os.path.join(voices_dir, f"{vid}_demo.wav")
        voices.append({
            "id": vid,
            "title": meta.get("title") or vid,
            "instruct": meta.get("instruct", ""),
            "ref_wav": ref_wav,
            "ref_text": ref_text,
            "demo": demo if os.path.isfile(demo) else ref_wav,
            "tempo": meta.get("tempo"),
        })
    return voices


class TTSEngine:
    """Qwen3-TTS Base: клон голоса по референсу, синтез русской речи."""

    def __init__(self, model_dir):
        self.model_dir = model_dir
        self.model = None
        self.sr = 24000
        self.device = "cuda:0"
        self._prompts = {}

    def is_loaded(self):
        return self.model is not None

    def load(self, log=None):
        if self.model is not None:
            return
        from qwen_tts import Qwen3TTSModel
        import torch

        log = log or (lambda *a: None)
        last = None
        self.device = "cpu"
        if torch.cuda.is_available():
            devices = [("cuda:0", torch.bfloat16), ("cpu", torch.float32)]
        else:
            log("Видеокарта NVIDIA/CUDA не найдена — работаю на CPU (будет медленно)")
            devices = [("cpu", torch.float32)]
        for device, dtype in devices:
            for attn in ("sdpa", None):
                try:
                    kwargs = {"device_map": device, "dtype": dtype}
                    if attn:
                        kwargs["attn_implementation"] = attn
                    t0 = time.time()
                    self.model = Qwen3TTSModel.from_pretrained(self.model_dir, **kwargs)
                    self.device = device
                    log(f"Qwen3-TTS загружен ({device}, {attn or 'default'}) за {time.time() - t0:.1f} с")
                    try:
                        log("языки: " + ", ".join(self.model.get_supported_languages() or []))
                    except Exception:
                        pass
                    return
                except Exception as e:  # пробуем другой режим attention / устройство
                    last = e
                    self.model = None
                    try:
                        if torch.cuda.is_available():
                            torch.cuda.empty_cache()
                    except Exception:
                        pass
        raise RuntimeError(f"Не удалось загрузить Qwen3-TTS: {last}")

    def unload(self):
        self.model = None
        self._prompts.clear()
        gc.collect()
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:
            pass

    def prepare_voice(self, ref_wav, ref_text):
        self.load()
        key = (os.path.abspath(ref_wav), ref_text)
        if key not in self._prompts:
            t0 = time.time()
            self._prompts[key] = self.model.create_voice_clone_prompt(
                ref_audio=ref_wav, ref_text=ref_text
            )
        return self._prompts[key]

    def synthesize(self, text, prompt, retries=2):
        """Текст -> (np.float32 mono, sample_rate)."""
        self.load()
        last = None
        for attempt in range(retries + 1):
            try:
                wavs, sr = self.model.generate_voice_clone(
                    text=text,
                    language="Russian",
                    voice_clone_prompt=prompt,
                    non_streaming_mode=True,
                )
                wav = np.asarray(wavs[0], dtype=np.float32).reshape(-1)
                if wav.size == 0:
                    raise RuntimeError("пустое аудио")
                return wav, int(sr)
            except Exception as e:
                last = e
                time.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"Ошибка синтеза: {last}")

    def synthesize_batch(self, texts, prompt, depth=0):
        """Несколько фрагментов за один вызов генерации (батч сильно быстрее).

        При ошибке (например, нехватка видеопамяти) рекурсивно делит батч
        пополам, вплоть до одиночных вызовов.
        """
        self.load()
        if not texts:
            return []
        try:
            wavs, sr = self.model.generate_voice_clone(
                text=list(texts),
                language=["Russian"] * len(texts),
                voice_clone_prompt=prompt,
                non_streaming_mode=True,
            )
            out = [(np.asarray(w, dtype=np.float32).reshape(-1), int(sr)) for w in wavs]
            if len(out) != len(texts) or any(w.size == 0 for w, _ in out):
                raise RuntimeError("некорректный вывод батча")
            return out
        except Exception as e:
            if len(texts) > 1 and depth < 4:
                try:
                    import torch
                    torch.cuda.empty_cache()
                except Exception:
                    pass
                mid = len(texts) // 2
                return (self.synthesize_batch(texts[:mid], prompt, depth + 1)
                        + self.synthesize_batch(texts[mid:], prompt, depth + 1))
            if len(texts) > 1:
                return [self.synthesize(t, prompt) for t in texts]
            raise RuntimeError(f"Ошибка синтеза: {e}")
