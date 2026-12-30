# -*- coding: utf-8 -*-
"""Добавить свой голос: аудио (10–20 сек) + текст, что в нём сказано -> voices/.

Пример:
  python tools/add_voice.py my_voice.wav "Текст, который произнесён в записи" --title "Мой голос"
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio", help="Аудиофайл с чистым голосом (10–20 сек, один говорящий)")
    ap.add_argument("text", help="Точный текст, который произнесён в записи")
    ap.add_argument("--title", default="Свой голос", help="Название голоса в списке")
    ap.add_argument("--id", dest="vid", default=None, help="Идентификатор (voice_custom_N)")
    args = ap.parse_args()

    voices = os.path.join(ROOT, "voices")
    os.makedirs(voices, exist_ok=True)
    if not args.vid:
        n = 1
        while os.path.exists(os.path.join(voices, f"voice_custom_{n}.json")):
            n += 1
        args.vid = f"voice_custom_{n}"
    ref_wav = os.path.join(voices, f"{args.vid}_ref.wav")
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", args.audio,
         "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", ref_wav],
        check=True,
    )
    with open(os.path.join(voices, f"{args.vid}_ref.txt"), "w", encoding="utf-8") as f:
        f.write(args.text.strip())
    with open(os.path.join(voices, f"{args.vid}.json"), "w", encoding="utf-8") as f:
        json.dump({"id": args.vid, "title": args.title, "instruct": "", "sr": 24000}, f,
                  ensure_ascii=False, indent=1)
    # демо для кнопки «Послушать» = сам референс
    demo_wav = os.path.join(voices, f"{args.vid}_demo.wav")
    try:
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", ref_wav,
             "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", demo_wav],
            check=True,
        )
    except Exception:
        pass
    print("Голос добавлен:", args.vid, "->", ref_wav)


if __name__ == "__main__":
    main()
