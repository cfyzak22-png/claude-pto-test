#!/usr/bin/env python3
"""Сборка нормативной базы P0.2.2n из полученных из сети материалов (папка --work) в profiles/basis.

Метод для приказов Минстроя (официальная публикация — скан без текстового слоя):
  1. официальный PDF publication.pravo.gov.ru → страницы (pypdfium2, отдельное окружение) → встроенный OCR Windows
     (tools/norm_ocr_windows.ps1) в двух проходах: 300 dpi цветной и 220 dpi в оттенках серого;
  2. текст пунктов — из вторичного источника (legalacts.ru, HTML);
  3. КАЖДЫЙ пункт сверяется с OCR официальной публикации по содержанию: буквы и цифры (регистр, ё/е, латинские
     буквы-двойники, пробелы и пунктуация не учитываются); сходство ≥ THRESHOLD; ни один фрагмент вторичного текста
     длиннее MAX_GAP знаков не отсутствует в официальном (фрагмент, пропущенный первым проходом OCR, засчитывается,
     если он есть во втором проходе); все числа пункта есть в официальном тексте (с учётом путаницы «З/3», «l/1»);
  4. в «проверенный» источник попадают только сверенные пункты; страница пункта = страница официального PDF, на
     которой он начинается; несверенные пункты вносятся без текста с неопределённостью.
Типографика (тире, кавычки, «N»/«№») — по вторичному источнику; сверено содержание, а не начертание знаков.
Реквизиты — по записи официального портала (наименование, дата, номер, регистрация в Минюсте, номер и дата
опубликования). Тексты, которые не удалось сверить с официальным источником, вносятся как вторичные (не выше B1).

    py -I -B tools/norm_build.py --work <папка загрузок> --out profiles/basis"""
import argparse, difflib, hashlib, html, json, re, shutil, sys
from collections import Counter
from pathlib import Path

THRESHOLD = 0.95
CTX = 3  # слов контекста с каждой стороны при проверке по второму проходу OCR
RETRIEVED = "2026-11-02"
FOLD = str.maketrans({"a": "а", "c": "с", "e": "е", "o": "о", "p": "р", "x": "х", "y": "у", "k": "к", "b": "в",
                      "h": "н", "m": "т", "l": "1", "t": "т", "ё": "е", "3": "з"})
FOLD_W = {k: v for k, v in FOLD.items() if k != ord("3")}  # для слов: цифры не складываются в буквы
OCR_DIGITS = str.maketrans({"З": "3", "з": "3", "l": "1", "I": "1", "|": "1", "О": "0", "O": "0"})


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def norm(s):
    return re.sub(r"[^0-9а-я]", "", (s or "").lower().translate(FOLD))


def numbers(s):
    return re.findall(r"\d+", s or "")


def ocr_numbers(raw):
    toks = []
    for t in raw.split():
        if re.fullmatch(r"[ЗзlI][.)]?", t) or (re.fullmatch(r"[\dЗзlI|ОO]+[.)/]?\S*", t) and re.search(r"\d", t)):
            t = t.translate(OCR_DIGITS)
        toks.append(t)
    return numbers(" ".join(toks))


def html_text(path, encoding="utf-8"):
    t = Path(path).read_text(encoding=encoding, errors="replace")
    t = re.sub(r"(?s)<(script|style).*?</\1>", "", t)
    t = html.unescape(re.sub(r"<[^>]+>", "\n", t))
    t = re.sub(r"[ \t ]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t)


def clean(s):
    """Склейка разрывов строк от гиперссылок справочной системы; пробелы перед знаками препинания."""
    s = " ".join(s.split())
    s = re.sub(r"\s+([,.;:)])", r"\1", s)
    return re.sub(r"\(\s+", "(", s)


def split_clauses(section):
    marks = list(re.finditer(r"(?m)^(\d+)\. ", section))
    return [(m.group(1), clean(section[m.start():marks[i + 1].start() if i + 1 < len(marks) else len(section)]))
            for i, m in enumerate(marks)]


def ocr_pages(path):
    """Текст страниц OCR: строки движка целиком; строки на одной высоте (движок делит выровненные по ширине строки)
    объединяются слева направо; строки — сверху вниз; номер страницы (колонтитул) отбрасывается."""
    out = []
    for p in json.loads(Path(path).read_text(encoding="utf-8-sig")):
        lines = {}
        for w in p.get("words") or []:
            lines.setdefault(w["l"], []).append(w)
        segs = []
        for ws in lines.values():
            ws.sort(key=lambda w: w["x"])
            segs.append({"c": sum(w["y"] + w["h"] / 2 for w in ws) / len(ws), "h": max(w["h"] for w in ws),
                         "x": ws[0]["x"], "t": " ".join(w["t"] for w in ws)})
        segs.sort(key=lambda s: s["c"])
        rows = []
        for sg in segs:
            if rows and abs(rows[-1][-1]["c"] - sg["c"]) <= 0.4 * max(sg["h"], rows[-1][-1]["h"]):
                rows[-1].append(sg)
            else:
                rows.append([sg])
        text = [" ".join(s["t"] for s in sorted(r, key=lambda s: s["x"])) for r in rows]
        while text and re.fullmatch(r"[\dЗзl]{1,3}", text[0].strip()):
            text = text[1:]
        out.append("\n".join(text) if text else " ".join(x for x in p["lines"] if x))
    return out


def _window(allp, c):
    """Окно OCR, лучше всего совпадающее с пунктом: кандидаты — начала, выведенные из совпадающих блоков."""
    sm = difflib.SequenceMatcher(None, allp, c, autojunk=False)
    starts = {max(0, b.a - b.b) for b in sm.get_matching_blocks() if b.size >= 12}
    m = sm.find_longest_match(0, len(allp), 0, len(c))
    starts.add(max(0, m.a - m.b))
    best = (0.0, 0)
    for start in starts:
        for d in range(-30, 31, 3):
            s0 = max(0, start + d)
            r = difflib.SequenceMatcher(None, allp[s0:s0 + len(c)], c, autojunk=False).ratio()
            if r > best[0]:
                best = (r, s0)
    return best


def words(s, ocr=False):
    """Нормализованные слова; в OCR «N2»/«N9» (знак №) приводятся к «n», цифры-двойники — к цифрам."""
    out = []
    for t in re.findall(r"[0-9A-Za-zА-Яа-яЁё]+", s or ""):
        if ocr and re.fullmatch(r"[NnМм№][29]", t):
            t = "n"
        elif ocr and t in ("З", "з", "l", "I"):
            t = t.translate(OCR_DIGITS)
        elif ocr and re.search(r"\d", t):
            t = t.translate(OCR_DIGITS)
        w = re.sub(r"[^0-9а-яa-z]", "", t.lower().translate(FOLD_W))
        if w:
            out.append(w)
    return out


def _digits(ws):
    return re.findall(r"\d+", " ".join(ws))


def _ocr_typo(a, b):
    """Похоже на ошибку распознавания: длины отличаются не более чем на 1 и различаются не более 2 знаков
    («юридшеского»/«юридического»), а не на приставку или слово («неквалифицированной»/«квалифицированной»)."""
    if abs(len(a) - len(b)) > 1 or not a or not b:
        return False
    diff = sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in
               difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if op != "equal")
    return diff <= 2 and len(a) >= 4


def word_diffs(sec, ocr, alt_norm):
    """Различия по словам. -> список неснятых расхождений (пустой — совпадает).
    замена — допустима как ошибка OCR, если отличие не более 2 знаков при разнице длины ≤ 1 и цифры одинаковы;
    слово есть только во вторичном тексте — допустимо, если оно вместе с CTX соседними словами с каждой стороны есть
    во втором проходе OCR;
    слово есть только в OCR — допустимо, если второй проход его не подтверждает (шум одного прохода)."""
    bad = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, sec, ocr, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        a, b = "".join(sec[i1:i2]), "".join(ocr[j1:j2])
        if op == "replace":
            if _ocr_typo(a, b) and _digits(sec[i1:i2]) == _digits(ocr[j1:j2]):
                continue
            if "".join(sec[max(0, i1 - CTX):i2 + CTX]) in alt_norm:
                continue
        elif op == "delete":
            if "".join(sec[max(0, i1 - CTX):i2 + CTX]) in alt_norm:
                continue
        elif op == "insert":
            ctx = "".join(sec[max(0, i1 - CTX):i1]) + b + "".join(sec[i1:i1 + CTX])
            if ctx not in alt_norm:
                continue
        bad.append(f"{op}: «{' '.join(sec[i1:i2])}» ↔ «{' '.join(ocr[j1:j2])}»")
    return bad


def _page_tokens(pages, rng):
    """Слова страниц раздела с позициями в общей строке знаков (вне раздела — заполнитель «#»)."""
    lo, hi = rng
    toks, allp = [], ""
    for i, p in enumerate(pages):
        ws = words(p, ocr=True)
        if lo <= i + 1 <= hi:
            for w in ws:
                toks.append((len(allp), w, i + 1))
                allp += w
        else:
            allp += "#" * sum(len(w) for w in ws)
    return toks, allp


def _word_window(toks, s0, n, sec):
    """Слова, покрывающие окно знаков [s0, s0+n], обрезанные по совпадению с пунктом."""
    win = [w for q, w, _ in toks if s0 - 15 <= q <= s0 + n + 5]
    m = difflib.SequenceMatcher(None, sec, win, autojunk=False).get_matching_blocks()
    if m and m[0].size:
        win = win[max(0, m[0].b - m[0].a):]
        m2 = difflib.SequenceMatcher(None, sec, win, autojunk=False).get_matching_blocks()
        last = max((b.b + b.size + (len(sec) - b.a - b.size) for b in m2 if b.size), default=len(win))
        win = win[:last]
    return win


def check(clause, pages, alt_pages, rng):
    """Сверка пункта с OCR официальной публикации (rng — страницы раздела). -> dict."""
    sec = words(clause)
    c = "".join(sec)
    toks, allp = _page_tokens(pages, rng)
    r, s0 = _window(allp, c)
    page = next((pg for q, _, pg in reversed(toks) if q <= s0), rng[0])
    need = Counter(numbers(clause))
    nums = any(all(Counter(ocr_numbers(" ".join(src[max(0, page - 1):page + 1])))[k] >= v for k, v in need.items())
               for src in (pages, alt_pages))
    win = _word_window(toks, s0, len(c), sec)
    # второй проход — только в его собственном окне этого пункта (не по всей странице: соседние пункты содержат
    # похожие фразы, например «в приложении № 4 к настоящему составу»)
    atoks, aallp = _page_tokens(alt_pages, rng)
    _, as0 = _window(aallp, c)
    alt = "".join(_word_window(atoks, as0, len(c), sec))
    bad = word_diffs(sec, win, alt)
    ok = r >= THRESHOLD and nums and not bad
    return {"page": page, "similarity": round(r, 4), "numbers_ok": nums, "word_diffs": bad[:8],
            "status": "сверено" if ok else "расхождение"}


def official_record(page_html, url):
    t = html_text(page_html)
    a = t.find("Приказ Министерства строительства", t.find("КАЛЕНДАРЬ ОПУБЛИКОВАНИЯ", t.find("КАЛЕНДАРЬ ОПУБЛИКОВАНИЯ") + 1))
    b = t.find("Страница №", a)
    rec = clean(t[a:b]).replace(" | ", " ")
    rec = re.sub(r"(Дата опубликования: \d\d\.\d\d\.\d{4}).*", r"\1", rec)
    return f"Запись официального интернет-портала правовой информации (publication.pravo.gov.ru)\n{url}\n{rec}\n"


def write_pages(by_page, n_pages, path, header):
    """Страницы = страницы официального PDF; заголовок части — только при смене части (не на каждой странице:
    иначе он стоял бы между пунктом и следующим пунктом и нарушал проверку полноты)."""
    pages, last = [], None
    for p in range(1, n_pages + 1):
        items = sorted(by_page.get(p, []), key=lambda x: (["приказ", "состав", "порядок"].index(x[0]), int(x[1])))
        body = [header] if p == 1 else []
        for part, no, t in items:
            if part != last:
                body.append("Приказ" if part == "приказ" else f"Приложение: {part}")
                last = part
            body.append(t)
        pages.append("\n".join(body))
    Path(path).write_text("\f".join(pages), encoding="utf-8")


def reader_json(ocr_json, pdf, out, tool="Windows.Media.Ocr (ru), 300 dpi"):
    pages = ocr_pages(ocr_json)
    data = {"format": "pto-reader-output/1", "tool": tool, "tool_version": "Windows 11", "method": "ocr",
            "input_sha256": sha(pdf), "blocks": [{"page": i, "zone": "страница", "text": t} for i, t in enumerate(pages, 1)]}
    Path(out).write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")


def build_344(W, S):
    pages, alt = ocr_pages(W / "ocr344.json"), ocr_pages(W / "ocr344b.json")
    p369, a369 = ocr_pages(W / "ocr369.json"), ocr_pages(W / "ocr369b.json")
    text = html_text(W / "legalacts_344.html")
    body = text[text.find("приказываю:"):]
    sections = [("приказ", "приказываю:", "Министр", (1, 2)),
                ("состав", "СОСТАВ\nИСПОЛНИТЕЛЬНОЙ", "Приложение N 1\nк составу", (3, 4)),
                ("порядок", "ПОРЯДОК\nВЕДЕНИЯ", "-->", (27, 29))]
    report, v2023, v2026, p5 = [], {}, {}, {}
    for part, start, end, rng in sections:
        a = body.find(start)
        b = body.find(end, a + len(start))
        for no, ct in split_clauses(body[a + len(start):b]):
            if (part, no) == ("порядок", "5"):
                # сводная редакция вторичного источника = исходная + подпункты «в», «г» (369/пр)
                i = ct.find(" в) ")
                orig = ct[:i].rstrip(";") + "."
                added = ct[i + 1:]
                r1 = {"part": part, "no": no, "label": "ред. приказа 344/пр", **check(orig, pages, alt, rng), "text": orig}
                r2 = {"part": part, "no": no, "label": "ред. приказа 369/пр (подпункты «в», «г»)",
                      **check(added, p369, a369, (2, 2)), "text": orig + " " + added,
                      "note": "исходная часть п. 5 сверена со сканом 344/пр (стр. 28), подпункты «в», «г» — со сканом "
                              "369/пр (стр. 2); в официальном тексте изменения точка в конце подп. «б» не заменена, "
                              "сводная редакция legalacts.ru ставит «;» — принята формулировка официальных текстов"}
                r2["status"] = "сверено" if (r1["status"] == r2["status"] == "сверено") else "расхождение"
                r2["page"] = r1["page"]
                report += [r1, r2]
                if r1["status"] == "сверено":
                    v2023.setdefault(r1["page"], []).append((part, no, orig))
                if r2["status"] == "сверено":
                    v2026.setdefault(r1["page"], []).append((part, no, r2["text"]))
                p5 = {"orig": r1, "new": r2}
                continue
            r = {"part": part, "no": no, "label": "ред. приказа 344/пр", **check(ct, pages, alt, rng), "text": ct}
            report.append(r)
            if r["status"] == "сверено":
                v2023.setdefault(r["page"], []).append((part, no, ct))
                v2026.setdefault(r["page"], []).append((part, no, ct))
    hdr = "Проверенный текст приказа Минстроя России от 16.05.2023 № 344/пр ({}): содержание каждого пункта сверено " \
          "с официальной публикацией http://publication.pravo.gov.ru/document/0001202306010019; страницы = страницы " \
          "официального PDF"
    write_pages(v2023, len(pages), S / "344_verified_2023.txt", hdr.format("исходная редакция"))
    write_pages(v2026, len(pages), S / "344_verified_2026-03-01.txt", hdr.format("редакция с 01.03.2026, приказ 369/пр"))
    return report, p5


def grk_articles(W, S):
    out = []
    for f, no in (("grk52.html", "52"), ("grk53.html", "53")):
        t = html_text(W / f)
        a = t.find(f"Статья {no}.", t.find("КонсультантПлюс: примечание") if "примечание" in t else 0)
        head = re.search(rf"Статья {no}\. [^\n]+", t[t.find('ГрК РФ Статья') if 'ГрК РФ Статья' in t else 0:])
        a = t.find("\n1. ", a)
        b = t.find("Комментарии к статье", a)
        lines = [ln for ln in t[a:b].split("\n")]
        keep, skip = [], False
        for ln in lines:
            s = ln.strip()
            if s.startswith("КонсультантПлюс: примечание"):
                skip = True
                continue
            if skip and re.match(r"^\d+(\.\d+)*\. ", s):
                skip = False
            if skip:
                continue
            keep.append(ln)
        body = re.sub(r"\((?:в ред\.|часть [^)]*введена|п\. [^)]*введен|абзац[^)]*введен|введена|введен)[^()]*(?:\([^()]*\)[^()]*)*\)", "",
                      "\n".join(keep))
        body = re.sub(r"(?m)^\s*Утратил[аи]? силу\.?.*$", lambda m: m.group(0), body)
        text = clean(f"{head.group(0) if head else 'Статья ' + no + '.'} " + body)
        text = text.replace(" \\ КонсультантПлюс", "")
        text = re.sub(r"\s*\(см\. текст в предыдущей редакции\)", "", text)
        out.append((no, text))
    (S / "grk_52_53_secondary.txt").write_text(
        "Вторичный источник: КонсультантПлюс, «Градостроительный кодекс Российской Федерации» от 29.12.2004 № 190-ФЗ "
        "(ред. от 04.08.2026, с изм. и доп., вступ. в силу с 01.09.2026); примечания и сведения об изменениях "
        "КонсультантПлюс удалены; с официальным текстом не сверено\n" + "\n".join(t for _, t in out) + "\nСтатья 54.",
        encoding="utf-8")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    W, B = Path(a.work), Path(a.out)
    S = B / "sources"
    (S / "official_pdf").mkdir(parents=True, exist_ok=True)
    for pdf in ("0001202306010019.pdf", "0001202507220009.pdf"):
        shutil.copyfile(W / pdf, S / "official_pdf" / pdf)
    report, p5 = build_344(W, S)
    reader_json(W / "ocr344.json", W / "0001202306010019.pdf", S / "344_official_ocr.json")
    reader_json(W / "ocr369.json", W / "0001202507220009.pdf", S / "369_official_ocr.json")
    (S / "344_official_record.txt").write_text(official_record(W / "0001202306010019.html",
                                               "http://publication.pravo.gov.ru/document/0001202306010019"), encoding="utf-8")
    (S / "369_official_record.txt").write_text(official_record(W / "0001202507220009.html",
                                               "http://publication.pravo.gov.ru/document/0001202507220009"), encoding="utf-8")
    g = html_text(W / "gost_51872.html")
    i = g.find("Основные сведения")
    (S / "gost_51872_record.txt").write_text(
        "Запись официального портала Росстандарта https://protect.gost.ru/gost/details/201cb77e-3cec-42a6-a47e-bad3caac224b\n"
        + "ГОСТ Р 51872-2024 Документация исполнительная геодезическая. Правила выполнения. Действует\n"
        + clean(g[i:g.find("Сведения о регистрации в МГС", i)]) + "\n", encoding="utf-8")
    grk = grk_articles(W, S)
    (B / "crosscheck_344.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps([{k: v for k, v in r.items() if k not in ("text", "note")} for r in report], ensure_ascii=False))
    print("ГрК:", [(n, len(t)) for n, t in grk])
    return 0


if __name__ == "__main__":
    sys.exit(main())
