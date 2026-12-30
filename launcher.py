# -*- coding: utf-8 -*-
"""Лаунчер Istratius Audiobooks: запускает app.py из встроенного Python (без консоли).

Поддерживает две раскладки:
  * портативная/установленная: <base>/python/pythonw.exe + <base>/app.py
  * папка разработки:          <base>/.venv/Scripts/pythonw.exe + <base>/app.py
"""
import os
import sys
import subprocess


def find_layout():
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(os.path.dirname(os.path.abspath(sys.executable)))
    candidates.append(os.path.dirname(os.path.abspath(__file__)))
    seen = set()
    for base in candidates:
        cur = base
        for _ in range(3):
            if cur in seen:
                break
            seen.add(cur)
            if os.path.isfile(os.path.join(cur, "app.py")):
                for pyw in (
                    os.path.join(cur, "python", "pythonw.exe"),
                    os.path.join(cur, ".venv", "Scripts", "pythonw.exe"),
                ):
                    if os.path.isfile(pyw):
                        return cur, pyw
            cur = os.path.dirname(cur)
    return candidates[0], None


def main():
    base, pyw = find_layout()
    app = os.path.join(base, "app.py")
    if not pyw or not os.path.isfile(app):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0,
                "Не найдены app.py или встроенный Python рядом с лаунчером.\n"
                "Запускайте «Аудиокниги.exe» из папки программы.",
                "Istratius Audiobooks", 0x10,
            )
        except Exception:
            pass
        return 1

    env = os.environ.copy()
    ff = os.path.join(base, "ffmpeg")
    if os.path.isdir(ff):
        env["PATH"] = ff + os.pathsep + env.get("PATH", "")
    # относительный путь к моделям/голосам считается от папки app.py
    subprocess.Popen([pyw, app] + sys.argv[1:], cwd=base, env=env)
    return 0


if __name__ == "__main__":
    sys.exit(main())
