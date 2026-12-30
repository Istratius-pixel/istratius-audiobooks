# -*- coding: utf-8 -*-
import os, sys, time, shutil, glob
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
import app as appmod
from tkinterdnd2 import TkinterDnD

def pump(root, sec):
    end = time.time() + sec
    while time.time() < end:
        root.update(); time.sleep(0.03)

def wait(root, cond, timeout):
    end = time.time() + timeout
    while time.time() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.03)
    return False

# чистим конфиг/вывод для чистого теста
for p in [os.path.join(ROOT, "config.json")]:
    if os.path.exists(p): os.remove(p)
shutil.rmtree(os.path.join(ROOT, "tests", "out_gui"), ignore_errors=True)
msgs = []
appmod.messagebox.showinfo = lambda *a, **k: msgs.append(("info", a))
appmod.messagebox.showerror = lambda *a, **k: msgs.append(("error", a))
appmod.messagebox.askyesno = lambda *a, **k: True

root = TkinterDnD.Tk()
a = appmod.AudiobookApp(root)
pump(root, 0.5)
print("voices in combo:", list(a.voice_combo["values"]))
print("selected voice:", (a._current_voice() or {}).get("id"))
a.out_entry.delete(0, "end"); a.out_entry.insert(0, os.path.join(ROOT, "tests", "out_gui"))
a.music_var.set("generate"); a._update_music_state()
a._load_book(os.path.join(ROOT, "tests", "mini_book.txt"))
ok = wait(root, lambda: not a.loading_book and len(a.chapter_rows) > 0, 20)
print("book loaded:", ok, "chapters:", [(r["title"], r["selected"]) for r in a.chapter_rows])
# снимем выбор со второй главы и обратно — проверим тоггл
a.chapter_rows[1]["selected"] = False; a._fill_chapters(); pump(root, 0.2)
print("tree rows:", len(a.tv.get_children()), "row1 values:", a.tv.item("1")["values"])
a.chapter_rows[1]["selected"] = True; a._fill_chapters(); pump(root, 0.2)

t0 = time.time()
a._start()
print("started, working:", a.working, "run btn:", str(a.btn_run["state"]))
ok = wait(root, lambda: not a.working, 420)
print("finished:", ok, "in", round(time.time() - t0, 1), "s", "status:", a.status_label.cget("text")[:100])
print("msgs:", [(m[0], str(m[1])[:1200]) for m in msgs])
print("LOG:" + a.log_text.get("1.0", "end"))
print("result_dir:", a.result_dir)
if a.result_dir and os.path.isdir(a.result_dir):
    for fn in sorted(os.listdir(a.result_dir)):
        print("  ", fn, os.path.getsize(os.path.join(a.result_dir, fn)))
print("btn_open state:", str(a.btn_open["state"]), "progress:", a.progress["value"], a.percent_label.cget("text"))
# скриншот окна
try:
    from PIL import ImageGrab
    ImageGrab.grab().save(os.path.join(ROOT, "tests", "out_gui_shot.png"))
    print("screenshot saved")
except Exception as e:
    print("shot err", e)
a.on_close()
