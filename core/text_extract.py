# -*- coding: utf-8 -*-
"""Извлечение глав и текста из PDF / EPUB / FB2 / DOCX / TXT."""
import base64
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import List, Optional


@dataclass
class Chapter:
    title: str
    text: str


@dataclass
class Book:
    title: str
    author: str
    chapters: List[Chapter]
    cover_path: Optional[str] = None
    fmt: str = ""


SUPPORTED_EXTS = (".pdf", ".epub", ".fb2", ".docx", ".txt")

_WS_RE = re.compile(r"[ \t\u00a0]+")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_DIGITS_ONLY_RE = re.compile(r"^\d{1,4}$")


def clean_paragraph(text):
    text = (text or "").replace("\u00ad", "").replace("\u200b", "").replace("\ufeff", "")
    text = _CTRL_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text.replace("\n", " "))
    return text.strip()


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def _pdf_join_block_lines(lines):
    out = ""
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        if not out:
            out = ln
        elif (out.endswith("-") and len(out) > 1 and out[-2].isalpha()
              and ln[:1].islower()):
            out = out[:-1] + ln
        else:
            out = out + " " + ln
    return out


def _pdf_clean_block(text):
    text = (text or "").replace("\u00ad", "").replace("\u200b", "").replace("\ufeff", "")
    text = _CTRL_RE.sub(" ", text)
    lines = []
    for ln in text.splitlines():
        ln = _WS_RE.sub(" ", ln).strip()
        if not ln:
            continue
        if _DIGITS_ONLY_RE.match(ln):               # одинокие номера страниц
            continue
        if len(ln) <= 3 and all(ch in ".,;:-–—•·*" for ch in ln):
            continue
        lines.append(ln)
    return _pdf_join_block_lines(lines)


_MARGIN_BAND = 0.10
_PAGE_NUM_RE = re.compile(
    r"^[\s\-–—•·.]*(?:стр\.?|page|p\.)?\s*(?:\d{1,4}|[ivxlcdm]{1,7})"
    r"\s*(?:(?:/|из|of)\s*\d{1,4})?[\s\-–—•·.]*$", re.I)


def _norm_margin_text(text):
    t = (text or "").replace("\u00ad", "").replace("\u200b", "").replace("\ufeff", "")
    t = _CTRL_RE.sub(" ", t)
    return _WS_RE.sub(" ", t.replace("\n", " ")).strip().lower()


def _in_margin_band(bbox, page_height):
    if not bbox or len(bbox) < 4:
        return False
    return (bbox[3] <= page_height * _MARGIN_BAND
            or bbox[1] >= page_height * (1.0 - _MARGIN_BAND))


def _is_page_number_text(text):
    return bool(_PAGE_NUM_RE.match(_norm_margin_text(text)))


def _pdf_running_margins(doc):
    """Находит повторяющиеся колонтитулы (верх/низ страницы) по всему PDF.

    Блок в верхней/нижней полосе считается колонтитулом, если его текст
    (или тот же текст с заменой цифр на #) встречается минимум на 20% страниц.
    """
    total = 0
    exact_pages = {}
    mask_pages = {}
    for page in doc:
        total += 1
        try:
            blocks = page.get_text("blocks", sort=True)
        except Exception:
            continue
        h = page.rect.height
        page_keys, page_masks = set(), set()
        for b in blocks:
            if len(b) < 7 or b[6] != 0:
                continue
            if not _in_margin_band(b[:4], h):
                continue
            key = _norm_margin_text(b[4] or "")
            if not key:
                continue
            page_keys.add(key)
            page_masks.add(re.sub(r"\d+", "#", key))
        for k in page_keys:
            exact_pages.setdefault(k, set()).add(total)
        for k in page_masks:
            mask_pages.setdefault(k, set()).add(total)
    thresh = max(3, int(total * 0.20 + 0.999))
    exact = {k for k, ps in exact_pages.items() if len(ps) >= thresh}
    masks = {k for k, ps in mask_pages.items()
             if len(ps) >= thresh and len(k) <= 140}
    return {"exact": exact, "mask": masks}


def _skip_margin_block(bbox, raw_text, skip_margin, page_height):
    if not skip_margin or not _in_margin_band(bbox, page_height):
        return False
    key = _norm_margin_text(raw_text)
    if not key:
        return False
    if _is_page_number_text(raw_text):
        return True
    if key in skip_margin.get("exact", ()):
        return True
    return re.sub(r"\d+", "#", key) in skip_margin.get("mask", ())


def _pdf_page_text(page, skip_margin=None):
    """Абзацы страницы, разделённые пустой строкой."""
    try:
        blocks = page.get_text("blocks", sort=True)
    except Exception:
        return ""
    h = page.rect.height
    parts = []
    for b in blocks:
        if len(b) >= 7 and b[6] != 0:               # блок-картинка
            continue
        raw = b[4] or ""
        if skip_margin and _skip_margin_block(b[:4], raw, skip_margin, h):
            continue
        t = _pdf_clean_block(raw)
        if t:
            parts.append(t)
    return "\n\n".join(parts)


def _pdf_heading_chapters(doc, pages, skip_margin=None):
    """Главы по заголовкам: ищем блоки с шрифтом крупнее основного."""
    # медианный размер шрифта основного текста (взвешенно по числу символов)
    sizes = []
    for page in doc:
        try:
            d = page.get_text("dict")
        except Exception:
            continue
        for block in d.get("blocks", []):
            if block.get("type", 0) != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    txt = (span.get("text") or "").strip()
                    if len(txt) >= 15:
                        sizes.append((round(float(span.get("size", 10)), 1), len(txt)))
    if not sizes:
        return []
    sizes.sort()
    total = sum(n for _, n in sizes)
    acc = 0
    body = sizes[0][0]
    for s, n in sizes:
        acc += n
        if acc >= total / 2:
            body = s
            break

    chapters = []
    cur_title = None
    cur_blocks = []

    def flush():
        nonlocal cur_title, cur_blocks
        if cur_title or cur_blocks:
            text = "\n\n".join(cur_blocks).strip()
            if text or cur_title:
                chapters.append(Chapter(cur_title or "Начало", text))
        cur_title, cur_blocks = None, []

    for page in doc:
        try:
            d = page.get_text("dict")
        except Exception:
            cur_blocks.append(_pdf_page_text(page))
            continue
        page_parts = []
        for block in d.get("blocks", []):
            if block.get("type", 0) != 0:
                continue
            lines = []
            max_size = 0.0
            bold = False
            for line in block.get("lines", []):
                ltxt = []
                for span in line.get("spans", []):
                    t = span.get("text") or ""
                    ltxt.append(t)
                    if t.strip():
                        max_size = max(max_size, float(span.get("size", 10)))
                        if span.get("flags", 0) & 16:     # bold
                            bold = True
                lines.append("".join(ltxt))
            raw_txt = "\n".join(lines)
            if skip_margin and _skip_margin_block(block.get("bbox"), raw_txt, skip_margin, page.rect.height):
                continue
            txt = _pdf_clean_block(raw_txt)
            if not txt:
                continue
            is_heading = (
                len(txt) <= 140
                and max_size >= body * 1.22
                and (len(txt.split()) <= 14 or max_size >= body * 1.5)
            )
            if is_heading and not re.fullmatch(r"[\d\s.\-–—]+", txt):
                if cur_blocks:
                    flush()
                if cur_title:
                    flush()
                cur_title = txt
                continue
            page_parts.append(txt)
        if page_parts and (cur_title or cur_blocks):
            # состыкуем абзацы так, чтобы не терять разрывы между страницами
            pass
        if page_parts:
            cur_blocks.append("\n\n".join(page_parts))
    flush()
    # убираем пустые главы-заголовки без текста
    chapters = [c for c in chapters if len(c.text.strip()) > 5]
    return chapters


def _split_pages_into_parts(pages, target_pages=20):
    parts = []
    total = len(pages)
    if total <= 0:
        return parts
    n = max(1, (total + target_pages - 1) // target_pages)
    per = (total + n - 1) // n
    for i in range(0, total, per):
        txt = "\n\n".join(pages[i:i + per]).strip()
        if txt:
            parts.append(Chapter(f"Часть {len(parts) + 1}", txt))
    return parts


def extract_pdf(path, work_dir=None):
    import pymupdf
    doc = pymupdf.open(path)
    try:
        if doc.needs_pass:
            raise ValueError("PDF защищён паролем — не могу прочитать текст")
        meta = doc.metadata or {}
        title = clean_paragraph(meta.get("title") or "")
        author = clean_paragraph(meta.get("author") or "")
        skip_margin = _pdf_running_margins(doc)
        pages = [_pdf_page_text(page, skip_margin) for page in doc]
        total = len(pages)
        if sum(len(p.strip()) for p in pages) < 30:
            raise ValueError(
                "В PDF не найден текстовый слой — возможно, это скан или фотографии страниц (OCR не поддерживается)."
            )

        chapters = []
        toc = doc.get_toc(simple=True) or []
        if toc:
            levels = [int(e[0]) for e in toc]
            min_level = min(levels)
            top = [e for e in toc if int(e[0]) == min_level]
            if len(top) < 2:
                top = toc
            entries = []
            seen = set()
            for lvl, ttl, page in top:
                try:
                    page = int(page)
                except Exception:
                    continue
                page = max(1, min(total, page))
                ttl = clean_paragraph(ttl or "")
                if not ttl:
                    continue
                if (page, ttl) in seen:
                    continue
                seen.add((page, ttl))
                entries.append((page, ttl))
            entries.sort(key=lambda x: x[0])
            if entries:
                first_page = entries[0][0]
                if first_page > 1:
                    pre = "\n\n".join(pages[: first_page - 1]).strip()
                    if len(pre) > 30:
                        chapters.append(Chapter("Начало", pre))
                for idx, (page, ttl) in enumerate(entries):
                    end = entries[idx + 1][0] if idx + 1 < len(entries) else total + 1
                    txt = "\n\n".join(pages[page - 1: end - 1]).strip()
                    if len(txt) > 5:
                        chapters.append(Chapter(ttl, txt))

        # оглавления нет или оно дало мало глав — пробуем по заголовкам
        if len(chapters) < 2:
            hch = _pdf_heading_chapters(doc, pages, skip_margin)
            if len(hch) >= 2 and sum(len(c.text) for c in hch) > 0.6 * sum(len(p) for p in pages):
                chapters = hch

        # последний резерв — части по ~20 страниц
        if not chapters:
            chapters = _split_pages_into_parts(pages, 20)

        # не читаем вслух оглавление и титул (короткие служебные главы)
        filtered = []
        for c in chapters:
            t = c.title.strip().lower()
            if re.match(r"^(содержание|оглавление|contents)(\s|$)", t):
                continue
            if len(c.text.strip()) < 80 and len(chapters) > 2:
                continue
            filtered.append(c)
        if filtered:
            chapters = filtered

        if not title:
            title = os.path.splitext(os.path.basename(path))[0]

        cover = None
        if work_dir:
            try:
                pix = doc[0].get_pixmap(dpi=110)
                cover = os.path.join(work_dir, "cover_auto.png")
                pix.save(cover)
            except Exception:
                cover = None
        return Book(title=title, author=author, chapters=chapters, cover_path=cover, fmt="pdf")
    finally:
        doc.close()


# ---------------------------------------------------------------------------
# EPUB
# ---------------------------------------------------------------------------

class _HTMLText(HTMLParser):
    BLOCK_TAGS = {
        "p", "div", "br", "li", "tr", "blockquote", "pre", "section", "article",
        "h1", "h2", "h3", "h4", "h5", "h6", "figcaption", "dd", "dt",
    }
    HEAD_TAGS = {"h1", "h2", "h3"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self._buf = []
        self._skip = 0
        self._heading = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self._skip += 1
        elif tag in self.HEAD_TAGS:
            self._flush()
            self._heading += 1
        elif tag in self.BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            if self._skip:
                self._skip -= 1
        elif tag in self.HEAD_TAGS:
            self._flush()
            self._heading = max(0, self._heading - 1)
        elif tag in self.BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self._skip:
            return
        self._buf.append(data)

    def _flush(self):
        if not self._buf:
            return
        t = clean_paragraph("".join(self._buf))
        self._buf = []
        if t:
            self.items.append(("h" if self._heading else "p", t))

    def close(self):
        super().close()
        self._flush()


def _epub_toc_map(toc, out):
    for item in toc or []:
        if isinstance(item, (list, tuple)):
            _epub_toc_map(item, out)
        else:
            title = getattr(item, "title", None)
            href = getattr(item, "href", None)
            if title and href:
                key = href.split("#")[0]
                out.setdefault(key, clean_paragraph(title))


def extract_epub(path, work_dir=None):
    import ebooklib
    from ebooklib import epub

    book = epub.read_epub(path, options={"ignore_ncx": True})
    title = ""
    author = ""
    try:
        md = book.get_metadata("DC", "title")
        if md:
            title = clean_paragraph(md[0][0])
        md = book.get_metadata("DC", "creator")
        if md:
            author = clean_paragraph(md[0][0])
    except Exception:
        pass

    toc_map = {}
    try:
        _epub_toc_map(book.toc, toc_map)
    except Exception:
        pass
    # ebooklib хранит href элементов как имя файла; сопоставим по суффиксу
    def toc_title(item):
        name = (item.get_name() or "").replace("\\", "/")
        if name in toc_map:
            return toc_map[name]
        for href, ttl in toc_map.items():
            if name.endswith(href) or href.endswith(name):
                return ttl
        return None

    items_by_id = {it.get_id(): it for it in book.get_items_of_type(ebooklib.ITEM_DOCUMENT)}
    spine_ids = []
    try:
        spine_ids = [sid for sid, _lin in book.spine]
    except Exception:
        spine_ids = list(items_by_id.keys())
    docs = [items_by_id[sid] for sid in spine_ids if sid in items_by_id]
    if not docs:
        docs = list(items_by_id.values())

    chapters = []
    for doc_item in docs:
        try:
            if doc_item.get_type() == ebooklib.ITEM_NAVIGATION:
                continue
            nm = (doc_item.get_name() or "").lower()
            if "nav" in nm or "toc" in nm:
                continue
            html = doc_item.get_content().decode("utf-8", "replace")
        except Exception:
            continue
        parser = _HTMLText()
        parser.feed(html)
        parser.close()
        items = parser.items
        if not items:
            continue
        doc_title = toc_title(doc_item)
        cur_title = doc_title
        cur_paras = []
        comp = 0

        def flush_chapter():
            nonlocal cur_title, cur_paras, comp
            text = "\n\n".join(cur_paras).strip()
            if text or (cur_title and len(text) > 0):
                if text:
                    chapters.append(Chapter(cur_title or f"Глава {len(chapters) + 1}", text))
            cur_paras = []

        for kind, txt in items:
            if kind == "h":
                if cur_paras:
                    flush_chapter()
                    cur_title = txt
                elif cur_title is None:
                    cur_title = txt
                elif txt.lower() == (cur_title or "").lower():
                    pass
                else:
                    # второй заголовок в том же документе — новая глава
                    if chapters and chapters[-1].title == cur_title and cur_title:
                        pass
                    cur_title = txt
            else:
                cur_paras.append(txt)
        flush_chapter()

    chapters = [c for c in chapters if len(c.text.strip()) > 5]
    if not chapters:
        raise ValueError("Не удалось извлечь текст из EPUB")

    cover = None
    if work_dir:
        try:
            for it in book.get_items():
                nm = (it.get_name() or "").lower()
                if "cover" in nm and it.get_type() in (ebooklib.ITEM_IMAGE, ebooklib.ITEM_COVER):
                    ext = os.path.splitext(nm)[1] or ".jpg"
                    cover = os.path.join(work_dir, "cover_auto" + ext)
                    with open(cover, "wb") as f:
                        f.write(it.get_content())
                    break
        except Exception:
            cover = None
    if not title:
        title = os.path.splitext(os.path.basename(path))[0]
    return Book(title=title, author=author, chapters=chapters, cover_path=cover, fmt="epub")


# ---------------------------------------------------------------------------
# FB2
# ---------------------------------------------------------------------------

def _local(tag):
    return tag.split("}")[-1] if isinstance(tag, str) else ""


def _fb2_text(el):
    return clean_paragraph("".join(el.itertext()))


def _fb2_first(node, name):
    for el in node.iter():
        if _local(el.tag) == name:
            return el
    return None


def extract_fb2(path, work_dir=None):
    tree = ET.parse(path)
    root = tree.getroot()
    title_el = _fb2_first(root, "book-title")
    title = clean_paragraph(title_el.text or "") if title_el is not None else ""
    authors = []
    for el in root.iter():
        if _local(el.tag) == "author":
            parts = []
            for ch in el:
                if _local(ch.tag) in ("first-name", "middle-name", "last-name"):
                    t = clean_paragraph(ch.text or "")
                    if t:
                        parts.append(t)
            if parts:
                authors.append(" ".join(parts))
    author = ", ".join(authors)

    body = None
    for el in root.iter():
        if _local(el.tag) == "body":
            body = el
            break
    if body is None:
        raise ValueError("В FB2 нет основного текста (body)")

    chapters = []

    def section_lines(sec):
        lines = []
        for ch in sec:
            name = _local(ch.tag)
            if name == "title":
                continue
            if name == "p":
                t = _fb2_text(ch)
                if t:
                    lines.append(t)
            elif name == "subtitle":
                t = _fb2_text(ch)
                if t:
                    lines.append(t)
            elif name in ("v",):            # стихотворение: строки отдельными абзацами
                t = _fb2_text(ch)
                if t:
                    lines.append(t)
            elif name == "epigraph":
                t = _fb2_text(ch)
                if t:
                    lines.append(t)
        return lines

    def walk(sec):
        subs = [ch for ch in sec if _local(ch.tag) == "section"]
        tit_el = next((ch for ch in sec if _local(ch.tag) == "title"), None)
        ttl = clean_paragraph("".join(tit_el.itertext())) if tit_el is not None else ""
        lines = section_lines(sec)
        if subs:
            if lines:
                chapters.append(Chapter(ttl or f"Глава {len(chapters) + 1}", "\n\n".join(lines)))
            for s in subs:
                walk(s)
        else:
            text = "\n\n".join(lines).strip()
            if text:
                chapters.append(Chapter(ttl or f"Глава {len(chapters) + 1}", text))

    top_sections = [ch for ch in body if _local(ch.tag) == "section"]
    for s in top_sections:
        walk(s)
    if not chapters:
        # бывает, что текст лежит прямо в body без section
        lines = []
        for ch in body:
            if _local(ch.tag) == "p":
                t = _fb2_text(ch)
                if t:
                    lines.append(t)
        if lines:
            chapters.append(Chapter("Книга", "\n\n".join(lines)))

    chapters = [c for c in chapters if len(c.text.strip()) > 5]
    if not chapters:
        raise ValueError("Не удалось извлечь текст из FB2")

    cover = None
    if work_dir:
        try:
            coverpage = _fb2_first(root, "coverpage")
            binaries = {}
            for el in root.iter():
                if _local(el.tag) == "binary":
                    binaries[(el.attrib.get("id") or "").strip()] = (
                        el.attrib.get("content-type") or "image/jpeg",
                        (el.text or "").strip(),
                    )
            hrefs = []
            if coverpage is not None:
                for el in coverpage.iter():
                    if _local(el.tag) == "image":
                        for k, v in el.attrib.items():
                            if _local(k) == "href":
                                hrefs.append(v)
            data = None
            for h in hrefs:
                bid = h.lstrip("#")
                if bid in binaries:
                    data = binaries[bid]
                    break
            if data is None and binaries:
                # часто обложка — первая картинка с "cover" в id
                for bid, val in binaries.items():
                    if "cover" in bid.lower():
                        data = val
                        break
            if data:
                ctype, b64 = data
                ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}.get(ctype, ".jpg")
                cover = os.path.join(work_dir, "cover_auto" + ext)
                with open(cover, "wb") as f:
                    f.write(base64.b64decode(b64))
        except Exception:
            cover = None
    if not title:
        title = os.path.splitext(os.path.basename(path))[0]
    return Book(title=title, author=author, chapters=chapters, cover_path=cover, fmt="fb2")


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------

def extract_docx(path, work_dir=None):
    from docx import Document
    doc = Document(path)
    title = clean_paragraph((doc.core_properties.title or "").strip())
    author = clean_paragraph((doc.core_properties.author or "").strip())
    chapters = []
    cur_title = None
    cur_paras = []

    def flush():
        nonlocal cur_title, cur_paras
        text = "\n\n".join(cur_paras).strip()
        if text:
            chapters.append(Chapter(cur_title or f"Глава {len(chapters) + 1}", text))
        cur_title, cur_paras = None, []

    for p in doc.paragraphs:
        txt = clean_paragraph(p.text)
        if not txt:
            continue
        style = ""
        try:
            style = (p.style.name or "") if p.style is not None else ""
        except Exception:
            style = ""
        sl = style.lower()
        is_heading = (
            sl.startswith("heading") or sl.startswith("заголовок")
            or sl in ("title", "название")
        )
        if is_heading:
            if cur_title is not None or cur_paras:
                flush()
            cur_title = txt
        else:
            cur_paras.append(txt)
    flush()

    chapters = [c for c in chapters if len(c.text.strip()) > 5]
    if not chapters:
        raise ValueError("Не удалось извлечь текст из DOCX")
    if not title:
        title = os.path.splitext(os.path.basename(path))[0]
    return Book(title=title, author=author, chapters=chapters, cover_path=None, fmt="docx")


# ---------------------------------------------------------------------------
# TXT
# ---------------------------------------------------------------------------

_CHAPTER_RE = re.compile(
    r"^\s*(?:глава|часть|книга|том|раздел|пролог|эпилог|введение|заключение|предисловие|"
    r"интерлюдия|chapter|part|prologue|epilogue|book)\b[^\n]{0,90}$",
    re.I,
)


def _read_text_file(path):
    with open(path, "rb") as f:
        data = f.read()
    for enc in ("utf-8-sig", "utf-8", "cp1251", "koi8-r", "utf-16"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return data.decode("utf-8", "replace")


def extract_txt(path, work_dir=None):
    text = _read_text_file(path).replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    chapters = []
    cur_title = None
    cur_paras = []
    para_buf = []

    def flush_para():
        nonlocal para_buf
        if para_buf:
            t = clean_paragraph(" ".join(para_buf))
            if t:
                cur_paras.append(t)
            para_buf = []

    def flush_chapter():
        nonlocal cur_title, cur_paras
        flush_para()
        if cur_paras:
            chapters.append(Chapter(cur_title or f"Глава {len(chapters) + 1}", "\n\n".join(cur_paras)))
        cur_title, cur_paras = None, []

    title_extra = ""
    first_content_seen = False
    for line in lines:
        s = line.strip()
        if not s:
            flush_para()
            continue
        if not first_content_seen:
            first_content_seen = True
            if (len(s) < 80 and not _CHAPTER_RE.match(s) and not cur_paras and cur_title is None):
                title_extra = clean_paragraph(s)
                continue
        if _CHAPTER_RE.match(s) and len(s) < 90:
            flush_chapter()
            cur_title = s
            continue
        para_buf.append(s)
    flush_chapter()

    chapters = [c for c in chapters if len(c.text.strip()) > 5]
    if not chapters:
        raise ValueError("Файл пуст или в нём нет текста")
    title = title_extra or os.path.splitext(os.path.basename(path))[0]
    return Book(title=title, author="", chapters=chapters, cover_path=None, fmt="txt")


# ---------------------------------------------------------------------------

def extract_book(path, work_dir=None):
    """Главная функция: путь к файлу -> Book(title, author, chapters...)."""
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Файл не найден: {path}")
    ext = os.path.splitext(path)[1].lower()
    if work_dir:
        os.makedirs(work_dir, exist_ok=True)
    if ext == ".pdf":
        return extract_pdf(path, work_dir)
    if ext == ".epub":
        return extract_epub(path, work_dir)
    if ext == ".fb2":
        return extract_fb2(path, work_dir)
    if ext == ".docx":
        return extract_docx(path, work_dir)
    if ext == ".txt":
        return extract_txt(path, work_dir)
    raise ValueError(f"Формат {ext} не поддерживается (нужен PDF, EPUB, FB2, DOCX или TXT)")
