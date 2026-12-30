# -*- coding: utf-8 -*-
import os, sys, glob
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from core.text_extract import extract_book
from core.text_prep import make_chunks, normalize_for_tts

# 1) реальная книга PDF
pdfs = glob.glob(r"D:/Книга Human Design/v3/output/*.pdf")
if pdfs:
    b = extract_book(sorted(pdfs)[0])
    print("PDF:", b.title, "|", b.author, "| chapters:", len(b.chapters), "| fmt", b.fmt)
    for c in b.chapters[:8]:
        print("   -", c.title, "|", len(c.text))
    ch = b.chapters[1] if len(b.chapters) > 1 else b.chapters[0]
    chunks = make_chunks(ch.text)
    print("   chunks in chapter:", len(chunks), "| first:", chunks[0].text[:120])

# 2) txt
txt = os.path.join(ROOT, "tests", "sample.txt")
open(txt, "w", encoding="utf-8").write("Тестовая книга\n\nГлава 1. Начало\n\nПервый абзац с числом 2024 году.\nПродолжение абзаца.\n\nВторой абзац.\n\nГлава 2. Конец\n\nПоследний абзац.")
b = extract_book(txt); print("TXT:", b.title, len(b.chapters), [c.title for c in b.chapters], [c.text[:30] for c in b.chapters])

# 3) docx
from docx import Document
d = Document(); d.core_properties.title = "DOCX книга"; d.core_properties.author = "Автор"
d.add_paragraph("Предисловие текст.")
d.add_heading("Глава 1. Старт", level=1); d.add_paragraph("Текст первой главы.")
d.add_heading("Глава 2. Финал", level=1); d.add_paragraph("Текст второй главы.")
dp = os.path.join(ROOT, "tests", "sample.docx"); d.save(dp)
b = extract_book(dp); print("DOCX:", b.title, "|", b.author, len(b.chapters), [(c.title, len(c.text)) for c in b.chapters])

# 4) fb2
fb = os.path.join(ROOT, "tests", "sample.fb2")
open(fb, "w", encoding="utf-8").write('''<?xml version="1.0" encoding="utf-8"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">
<description><title-info><book-title>FB2 книга</book-title><author><first-name>Иван</first-name><last-name>Петров</last-name></author></title-info></description>
<body><section><title><p>Глава 1. Пролог</p></title><p>Первый абзац.</p><p>Второй <emphasis>абзац</emphasis>.</p></section>
<section><title><p>Глава 2</p></title><section><title><p>2.1 Подглава</p></title><p>Текст подглавы.</p></section></section></body></FictionBook>''')
b = extract_book(fb); print("FB2:", b.title, "|", b.author, len(b.chapters), [(c.title, c.text[:30]) for c in b.chapters])

# 5) epub
from ebooklib import epub
eb = epub.EpubBook(); eb.set_identifier("id1"); eb.set_title("EPUB книга"); eb.set_language("ru"); eb.add_author("Пётр Сидоров")
c1 = epub.EpubHtml(title="Глава 1", file_name="ch1.xhtml", lang="ru"); c1.content = "<h1>Глава 1. Утро</h1><p>Первый абзац.</p><p>Второй абзац.</p>"
c2 = epub.EpubHtml(title="Глава 2", file_name="ch2.xhtml", lang="ru"); c2.content = "<h2>Глава 2. Вечер</h2><p>Третий абзац.</p>"
eb.add_item(c1); eb.add_item(c2); eb.toc = [epub.Link("ch1.xhtml", "Глава 1. Утро", "ch1"), epub.Link("ch2.xhtml", "Глава 2. Вечер", "ch2")]
eb.add_item(epub.EpubNcx()); eb.add_item(epub.EpubNav()); eb.spine = ["nav", c1, c2]
ep = os.path.join(ROOT, "tests", "sample.epub"); epub.write_epub(ep, eb)
b = extract_book(ep); print("EPUB:", b.title, "|", b.author, len(b.chapters), [(c.title, c.text[:30]) for c in b.chapters])
