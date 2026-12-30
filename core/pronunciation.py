# -*- coding: utf-8 -*-
"""Проверка ударений в синтезированных фрагментах (через meter2).

Базовая Qwen3-TTS иногда ставит ударение по-разному в одинаковых фразах.
Для слов из stress_expected.json конвейер проверяет готовый фрагмент и при
ошибке пересинтезирует его (см. pipeline.py). Если модель-детектор
(wav2vec2 + tools/meter2) не установлена, проверка просто пропускается.
"""
import json
import os
import re
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED_PATH = os.path.join(ROOT, "stress_expected.json")
METER2_DIR = os.path.join(ROOT, "tools", "meter2")
CTC_DIR = os.path.join(ROOT, "models", "wav2vec2-large-xlsr-53-russian")
HEAD_PATH = os.path.join(METER2_DIR, "head.pt")

_WORD_RE = re.compile(r"[А-Яа-яЁё]+(?:-[А-Яа-яЁё]+)*")

_lock = threading.Lock()
_mod = None
_tried = False
_expected = None


def _load_expected():
    global _expected
    if _expected is None:
        try:
            with open(EXPECTED_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            _expected = {str(k).lower(): int(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except Exception:
            _expected = {}
    return _expected


def available():
    return (os.path.isdir(CTC_DIR) and os.path.isfile(HEAD_PATH)
            and os.path.isfile(os.path.join(METER2_DIR, "meter2.py")))


def _get_meter2():
    global _mod, _tried
    with _lock:
        if _mod is None and not _tried:
            _tried = True
            if available():
                os.environ.setdefault("METER2_CTC", CTC_DIR)
                os.environ.setdefault("METER2_HEAD", HEAD_PATH)
                os.environ.setdefault("METER2_DEVICE", "cpu")
                if METER2_DIR not in sys.path:
                    sys.path.insert(0, METER2_DIR)
                try:
                    import meter2 as m
                    _mod = m
                except Exception:
                    _mod = None
    return _mod


def targets_in(text):
    """Слова из текста, для которых мы умеем проверять ударение."""
    exp = _load_expected()
    found = []
    for m in _WORD_RE.finditer((text or "").lower()):
        w = m.group(0)
        if w in exp and w not in found:
            found.append(w)
    return found


def check(wav, sr, text):
    """True, если у всех целевых слов из text ударение на ожидаемом слоге.

    Если детектор недоступен или слово не удалось выровнять — не мешаем
    синтезу (возвращаем True).
    """
    targets = targets_in(text)
    if not targets:
        return True
    m = _get_meter2()
    if m is None:
        return True
    exp = _load_expected()
    try:
        res = m.judge(wav, sr, text)
    except Exception:
        return True
    by_word = {}
    for r in res:
        by_word.setdefault(str(r.get("word", "")).lower(), r)
    for w in targets:
        r = by_word.get(w)
        if not r or r.get("best") is None:
            continue
        if int(r["best"]) != exp[w]:
            return False
    return True
