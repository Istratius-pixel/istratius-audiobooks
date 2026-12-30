# -*- coding: utf-8 -*-
"""Расстановка ударений для stress-модели Qwen3-TTS.

RUAccent (MIT) расставляет ударения («+» перед ударной гласной) и возвращает «ё»,
затем маркеры переводятся в комбинируемый акцент U+0301 после ударной гласной —
именно этот формат понимает модель Qwen3-TTS-12Hz-1.7B-RU-Stress-CF.
Свои ударения для терминов, которых нет в словаре RUAccent, задаются в
stress_overrides.json и в _custom_marked (бодигра́ф и т.п.).
"""
import json
import os
import re
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUACCENT_DIR = os.path.join(ROOT, "models", "ruaccent")
OVERRIDES_PATH = os.path.join(ROOT, "stress_overrides.json")

_WORD_RE = re.compile(r"[А-Яа-яЁё\u0301]+")
_PLUS_RE = re.compile(r"\+([аеёиоуыэюяАЕЁИОУЫЭЮЯ])")
_ACUTE = "\u0301"

_acc = None
_acc_tried = False
_acc_lock = threading.Lock()


def _get_accent(log=None):
    global _acc, _acc_tried
    with _acc_lock:
        if _acc is not None:
            return _acc
        if _acc_tried:
            return None
        _acc_tried = True
        try:
            from ruaccent import RUAccent
            t0 = time.time()
            acc = RUAccent()
            acc.load(omograph_model_size="turbo", use_dictionary=True,
                     device="CPU", workdir=RUACCENT_DIR)
            _acc = acc
            if log:
                log(f"RUAccent (ударения) загружен за {time.time() - t0:.1f} с")
        except Exception as e:
            _acc = None
            if log:
                log(f"RUAccent недоступен ({type(e).__name__}: {e}) — читаю без меток ударений")
        return _acc


def _load_overrides():
    try:
        with open(OVERRIDES_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {str(k).lower(): plus_to_acute(str(v)) for k, v in data.items()}
    except Exception:
        pass
    return {}


def plus_to_acute(text):
    """«бод+играф» / «+Это» / «Ещ+ё» -> «боди́граф» / «Э́то» / «Ещё»."""
    def repl(m):
        v = m.group(1)
        if v.lower() == "ё":
            return v
        return v + _ACUTE
    return _PLUS_RE.sub(repl, text).replace("+", "")


def _custom_marked(low):
    """Место для особых правил; сейчас всё задаётся в stress_overrides.json.

    Важно: метку U+0301 базовый Qwen3-TTS на слове «бодигра́ф» искажает
    («бодиграёв»), поэтому проблемные слова заменяются на удобопроизносимое
    написание (например, «боди-граф») прямо в словаре.
    """
    return None


def _fix_word(match, overrides):
    token = match.group(0)
    plain = token.replace(_ACUTE, "")
    if not plain:
        return token
    low = plain.lower()
    marked = _custom_marked(low)
    if marked is None:
        marked = overrides.get(low)
    if marked is None:
        return token
    if marked.startswith("!"):
        return marked[1:]          # точная замена (в т.ч. принудительно нижний регистр)
    if plain[:1].isupper():
        marked = marked[:1].upper() + marked[1:]
    return marked


def mark_stress(text, log=None):
    """Текст -> текст с U+0301 после ударной гласной (для stress-модели)."""
    if not text or not re.search(r"[А-Яа-яЁё]", text):
        return text
    acc = _get_accent(log)
    if acc is None:
        return text
    try:
        marked = acc.process_all(text)
    except Exception:
        return text
    marked = plus_to_acute(marked)
    overrides = _load_overrides()
    marked = _WORD_RE.sub(lambda m: _fix_word(m, overrides), marked)
    return re.sub(r"[ \t]+", " ", marked).strip()


def apply_overrides(text, voice_id=None):
    """Только словарные замены (stress_overrides.json), без RUAccent.

    Для конкретного голоса можно задать stress_overrides_<voice_id>.json —
    его записи перекрывают общий словарь (например, voice_4 произносит
    «бодиграф» правильно без дефиса, а старым голосам нужен «боди-граф»).
    """
    if not text:
        return text
    overrides = _load_overrides()
    if voice_id:
        p = os.path.join(ROOT, f"stress_overrides_{voice_id}.json")
        try:
            with open(p, "r", encoding="utf-8") as f:
                extra = json.load(f)
            if isinstance(extra, dict):
                for k, v in extra.items():
                    overrides[str(k).lower()] = plus_to_acute(str(v))
        except Exception:
            pass
    return _WORD_RE.sub(lambda m: _fix_word(m, overrides), text)


if __name__ == "__main__":
    samples = [
        "Взгляни на бодиграф. Девять геометрических фигур: квадраты, треугольники, ромбы. Это Центры.",
        "ЧАСТЬ II. ДЕВЯТЬ ЦЕНТРОВ: ГДЕ ТЫ И ГДЕ НЕ ТЫ",
        "В системе Дизайна Человека каждому Центру соответствует своя область. Ещё одна проверка: замок на двери.",
    ]
    for s in samples:
        print(mark_stress(s, log=print))
