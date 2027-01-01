#!/usr/bin/env python3
"""Синтетические контрольные страницы для сравнения OCR с ТОЧНЫМ эталоном (текст и рамки слов известны).

Запуск — в отдельном окружении (нужен Pillow):
    C:\\PTO-AI\\Claude_PTO_1.4_env\\Scripts\\python.exe -I -B tools/ocr_synth.py --out tests/data/ocr_control

Страницы: S1 — текст акта (номера, даты, единицы, марки кабелей и материалов, юридически значимые формулировки);
S2 — таблица материалов с рамками; S1s, S2s — те же страницы, «отсканированные» (поворот 0,6°, размытие, шум,
200 dpi). Разметка эталона: {{…}} — марка/обозначение, [[…]] — юридически значимая формулировка; категории слов —
«марка», «юридическое», «число_дата» (есть цифра), «текст». Все данные синтетические."""
import argparse, hashlib, json, math, random
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT = r"C:\Windows\Fonts\times.ttf"
FONT_T = r"C:\Windows\Fonts\arial.ttf"
W, H, DPI = 2480, 3508, 300
S1 = [
    "АКТ № 17-КЛ",
    "освидетельствования скрытых работ",
    "г. Новосибирск «15» апреля 2026 г.",
    "Объект: наружная кабельная линия 0,4 кВ от ТП-1124 до ВРУ-0,4 кВ жилого дома № 7 по ул. Садовой.",
    "1. К освидетельствованию предъявлены работы: прокладка кабеля {{АВБбШв 4х120-1}} в траншее на глубине 0,7 м "
    "от планировочной отметки, длина трассы 148,5 м.",
    "2. Работы выполнены по проектной документации шифр {{12/24-ЭС}} лист 3, отступлений [[не выявлено]].",
    "3. Применены: кабель {{АВБбШв 4х120-1}} ({{ГОСТ 31996-2012}}), кабель {{ВВГнг(А)-LS 5х10}}, кабель "
    "{{АПвБбШп 4х240(ож)-1}}, трубы {{ПНД 110×6,3 SDR17}} ({{ГОСТ 18599-2001}}), лента {{ЛСЭ-150}}, кабель "
    "{{NYM 3x2,5}}, песок по {{ГОСТ 8736-2014}}.",
    "4. Предъявлены: протокол измерения сопротивления изоляции № 45 от 14.04.2026 (R ≥ 0,5 МОм), паспорт № 3381.",
    "5. Начало работ 08.04.2026, окончание работ 14.04.2026.",
    "6. Работы выполнены в соответствии с проектной документацией, [[за исключением]] участка ПК2+15 – ПК2+40, "
    "где прокладка выполнена в трубе.",
    "7. Засыпка траншеи [[не допускается]] [[без]] освидетельствования [[и]] разрешается [[только]] после "
    "подписания настоящего акта.",
    "8. Сечение жил 120 мм², напряжение 1 кВ, глубина 0,7 м, температура воздуха –5 °С.",
    "9. Работы [[не]] могут быть закрыты [[до]] получения результатов испытаний, [[если иное не]] установлено "
    "проектом.",
]
S2_HEAD = ["№ п/п", "Наименование", "Марка, тип", "Ед. изм.", "Кол-во", "Документ о качестве"]
S2_ROWS = [
    ["1", "Кабель силовой", "{{АВБбШв 4х120-1}}", "м", "152,0", "сертификат № 03456"],
    ["2", "Кабель силовой", "{{ВВГнг(А)-LS 5х10}}", "м", "36,5", "паспорт № 1187"],
    ["3", "Труба гладкая", "{{ПНД 110×6,3 SDR17}}", "м", "24,0", "паспорт № 77-12"],
    ["4", "Муфта соединительная", "{{4ПСТ-1-70/120}}", "шт.", "2", "паспорт № 5501"],
    ["5", "Лента сигнальная", "{{ЛСЭ-150}}", "м", "150", "декларация № 12345/26"],
    ["6", "Песок", "{{ГОСТ 8736-2014}}", "м³", "12,6", "документ № 214"],
    ["7", "Кабель", "{{NYM 3x2,5}}", "м", "18", "сертификат № 0098765"],
    ["8", "Кабель", "{{АПвБбШп 4х240(ож)-1}}", "м", "9,5", "паспорт № 44"],
]
COLS = [170, 520, 620, 230, 240, 600]


def tokens(text):
    """-> [(слово, категория)] по разметке {{…}} и [[…]]."""
    import re
    plain, spans, i = "", [], 0
    for m in re.finditer(r"\{\{(.+?)\}\}|\[\[(.+?)\]\]", text):
        plain += text[i:m.start()]
        inner = m.group(1) or m.group(2)
        spans.append((len(plain), len(plain) + len(inner), "марка" if m.group(1) else "юридическое"))
        plain += inner
        i = m.end()
    plain += text[i:]
    out = []
    for m in re.finditer(r"\S+", plain):
        cat = next((c for a, b, c in spans if m.start() < b and m.end() > a), None)
        w = m.group(0)
        out.append((w, cat or ("число_дата" if any(c.isdigit() for c in w) else "текст")))
    return out


def page_text(draw, font, lines, x0=200, y0=250, width=2080, lead=1.45):
    words, y, size = [], y0, font.size
    for li, line in enumerate(lines):
        x = x0
        for w, cat in tokens(line):
            b = draw.textbbox((0, 0), w, font=font)
            wpx = b[2] - b[0]
            if x + wpx > x0 + width:
                x, y = x0, y + int(size * lead)
            draw.text((x, y), w, font=font, fill=0)
            bb = draw.textbbox((x, y), w, font=font)
            words.append({"t": w, "cat": cat, "line": li, "bbox": list(bb)})
            x += wpx + int(size * 0.28)
        y += int(size * lead * 1.25)
    return words


def page_table(draw, font):
    words, cells, x0, y0, rh = [], [], 120, 300, 110
    rows = [S2_HEAD] + S2_ROWS
    for ri, row in enumerate(rows):
        x, y = x0, y0 + ri * rh
        for ci, cell in enumerate(row):
            draw.rectangle([x, y, x + COLS[ci], y + rh], outline=0, width=3)
            cx = x + 14
            cw = []
            for w, cat in tokens(cell):
                cat = "текст" if ri == 0 and cat == "число_дата" else cat
                draw.text((cx, y + 32), w, font=font, fill=0)
                bb = draw.textbbox((cx, y + 32), w, font=font)
                words.append({"t": w, "cat": cat, "line": ri, "cell": [ri, ci], "bbox": list(bb)})
                cw.append(w)
                cx = bb[2] + int(font.size * 0.3)
            cells.append({"row": ri, "col": ci, "text": " ".join(cw)})
            x += COLS[ci]
    return words, cells


def scan(img, words, angle=0.6, scale=2 / 3, seed=7):
    """«Скан»: поворот, размытие, шум, 200 dpi. Рамки слов пересчитываются (центр поворота — центр страницы)."""
    rnd = random.Random(seed)
    r = img.rotate(angle, resample=Image.BICUBIC, fillcolor=255).filter(ImageFilter.GaussianBlur(0.9))
    px = r.load()
    for _ in range(int(W * H * 0.004)):
        px[rnd.randrange(W), rnd.randrange(H)] = rnd.choice((0, 90, 160))
    r = r.resize((int(W * scale), int(H * scale)), Image.BILINEAR)
    a = math.radians(angle)
    cx, cy = W / 2, H / 2
    out = []
    for w in words:
        x1, y1, x2, y2 = w["bbox"]
        mx, my = (x1 + x2) / 2 - cx, (y1 + y2) / 2 - cy
        # PIL rotate(angle) — против часовой стрелки на экране (ось y вниз)
        nx, ny = mx * math.cos(a) + my * math.sin(a) + cx, -mx * math.sin(a) + my * math.cos(a) + cy
        hw, hh = (x2 - x1) / 2, (y2 - y1) / 2
        out.append({**w, "bbox": [round((nx - hw) * scale), round((ny - hh) * scale), round((nx + hw) * scale),
                                  round((ny + hh) * scale)]})
    return r, out


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    gt = {"назначение": "синтетические контрольные страницы OCR (P0.2.3); эталон — точный текст и рамки слов",
          "страницы": {}}
    font, fontt = ImageFont.truetype(FONT, 50), ImageFont.truetype(FONT_T, 34)
    img = Image.new("L", (W, H), 255)
    w1 = page_text(ImageDraw.Draw(img), font, S1)
    img2 = Image.new("L", (W, H), 255)
    w2, cells = page_table(ImageDraw.Draw(img2), fontt)
    pages = {"S1": (img, w1, None), "S2": (img2, w2, cells)}
    for k, (im, ws, cl) in list(pages.items()):
        si, sw = scan(im, ws)
        pages[k + "s"] = (si, sw, cl)
    for k, (im, ws, cl) in pages.items():
        p = out / f"{k}.png"
        im.save(p, dpi=(DPI if not k.endswith("s") else 200,) * 2)
        gt["страницы"][k] = {"file": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                             "size": list(im.size), "words": ws, "cells": cl,
                             "вид": ("текст" if k.startswith("S1") else "таблица") + (", скан" if k.endswith("s") else "")}
    (out / "gt.json").write_text(json.dumps(gt, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: len(v["words"]) for k, v in gt["страницы"].items()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
