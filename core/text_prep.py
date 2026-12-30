# -*- coding: utf-8 -*-
"""Подготовка текста к озвучке: нормализация чисел/латиницы и нарезка на фразы."""
import re
from dataclasses import dataclass
from typing import List

from . import ru_norm

_WS_RE = re.compile(r"[ \t\u00a0]+")
_WORD_BEFORE_RE = re.compile(r"([A-Za-zА-Яа-яЁё0-9\-]+)$")
_BOUNDARY_RE = re.compile(r'([.!?…]+)([»”"\')\]]*)(\s+)')

_ABBREV = {
    "г", "гг", "в", "вв", "н", "э", "стр", "с", "рис", "табл", "см", "др", "пр",
    "т", "д", "п", "е", "к", "ж", "им", "ул", "кв", "руб", "млн", "млрд", "тыс",
    "проф", "акад", "доц", "англ", "рус", "нем", "франц", "лат", "греч", "гл",
    "разд", "ч", "ст", "пп", "о", "об", "обл", "р-н", "пос", "дер", "гор", "коп",
    "чел", "экз", "тел", "факс", "инд", "код", "ок", "прим", "ср", "напр", "тов",
    "св", "г-н", "г-жа", "mr", "mrs", "ms", "dr", "prof", "st", "jr", "sr", "vs",
    "etc", "eg", "ie", "fig", "no", "vol", "pp", "inc", "ltd", "co", "corp",
    "approx", "dept", "est", "al",
}


@dataclass
class Chunk:
    text: str          # нормализованный текст для синтеза
    raw: str           # исходный текст (для превью)
    pause_after: float # пауза после фразы, сек


def normalize_for_tts(text):
    """Числа/даты/проценты/латиница/римские цифры -> слова для TTS."""
    return ru_norm.normalize(ru_norm.speakable(text))


def split_sentences(paragraph):
    text = paragraph.strip()
    if not text:
        return []
    sentences = []
    start = 0
    for m in _BOUNDARY_RE.finditer(text):
        prev = text[: m.start(1)]
        wm = _WORD_BEFORE_RE.search(prev)
        word = wm.group(1) if wm else ""
        nxt = text[m.end(3):]
        if not nxt:
            break
        if len(word) == 1 and word.isalpha():
            continue
        if word.lower() in _ABBREV:
            continue
        first = nxt.lstrip()[:1]
        if not first:
            break
        if not (first.isupper() or first.isdigit() or first in '«"\'“—–-('):
            continue
        s = text[start: m.end(2)].strip()
        if s:
            sentences.append(s)
        start = m.end(3)
    tail = text[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences


def split_long_sentence(s, limit=650):
    """Режем только очень длинные предложения и только по знакам препинания
    (никогда по пробелу/середине фразы — иначе появляются паузы не к месту)."""
    if len(s) <= limit:
        return [s]
    parts = []
    rest = s
    while len(rest) > limit:
        window = rest[:limit]
        cut = -1
        for sep in ("; ", ": ", " — ", " – ", ", "):
            idx = window.rfind(sep)
            if idx > limit * 0.4:
                cut = max(cut, idx + len(sep))
        if cut <= 0:
            break  # нет подходящей пунктуации — оставляем предложение целиком
        piece = rest[:cut].strip()
        if piece:
            parts.append(piece)
        rest = rest[cut:].strip()
    if rest:
        parts.append(rest)
    return parts


def _glue_paragraphs(paragraphs):
    """Склеивает «ложные абзацы» (разрыв строки посреди предложения)."""
    out = []
    for para in paragraphs:
        if out:
            prev = out[-1].rstrip()
            if (prev and prev[-1] not in ".!?…:;»\"')"
                    and re.match(r"^[а-яё]", para)):
                out[-1] = prev + " " + para
                continue
        out.append(para)
    return out


def _join_chunk_text(a, b):
    """Соединяет два коротких фрагмента, ставя точку, если её нет в конце."""
    a, b = (a or "").strip(), (b or "").strip()
    if not a:
        return b
    if not b:
        return a
    if a[-1] in ".!?…:;»\"')":
        return a + " " + b
    return a + ". " + b


def _merge_short_chunks(chunks, min_short=80):
    """Склеивает слишком короткие фрагменты с соседними.

    Короткие куски вроде заголовка «Коротко» или обрывка строки модель иногда
    озвучивает другим тембром и с отдельной интонацией; лучше отдавать их
    одним фрагментом с продолжением.
    """
    if len(chunks) <= 1:
        return chunks
    out = []
    for c in chunks:
        if out and len(out[-1].text) < min_short:
            prev = out[-1]
            out[-1] = Chunk(
                text=_join_chunk_text(prev.text, c.text),
                raw=(prev.raw + " " + c.raw)[:400],
                pause_after=c.pause_after,
            )
        else:
            out.append(c)
    if len(out) > 1 and len(out[-1].text) < min_short:
        c = out.pop()
        prev = out[-1]
        out[-1] = Chunk(
            text=_join_chunk_text(prev.text, c.text),
            raw=(prev.raw + " " + c.raw)[:400],
            pause_after=c.pause_after,
        )
    return out


def make_chunks(chapter_text, min_len=140, max_len=450, chunk_pause=0.45, para_pause=0.65):
    """Режет текст главы на фразы, не разрывая предложения; паузы — по знакам
    препинания: 0.45 с между предложениями (граница фрагмента), 0.65 с между абзацами."""
    chunks: List[Chunk] = []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", chapter_text or "") if p.strip()]
    paragraphs = _glue_paragraphs(paragraphs)
    for para in paragraphs:
        norm_para = normalize_for_tts(para)
        norm_para = _WS_RE.sub(" ", norm_para.replace("*", " ")).strip()
        if not norm_para:
            continue
        raw_para = _WS_RE.sub(" ", para.replace("\n", " ")).strip()
        sents = []
        for sent in split_sentences(norm_para):
            sents.extend(split_long_sentence(sent))
        sents = [s for s in sents if any(ch.isalnum() for ch in s)]
        if not sents:
            continue
        cur, cur_len = [], 0
        para_chunks = []
        for s in sents:
            if cur and cur_len + len(s) + 1 > max_len:
                para_chunks.append(" ".join(cur))
                cur, cur_len = [], 0
            cur.append(s)
            cur_len += len(s) + 1
            if cur_len >= min_len:
                para_chunks.append(" ".join(cur))
                cur, cur_len = [], 0
        if cur:
            para_chunks.append(" ".join(cur))
        for i, txt in enumerate(para_chunks):
            raw = raw_para if len(para_chunks) == 1 else txt
            chunks.append(Chunk(
                text=txt,
                raw=raw[:400],
                pause_after=para_pause if i == len(para_chunks) - 1 else chunk_pause,
            ))
    return _merge_short_chunks(chunks)
