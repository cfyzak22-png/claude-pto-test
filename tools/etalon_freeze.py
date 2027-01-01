#!/usr/bin/env python3
"""Фиксация измеряемой части эталона P0.2.4 по SHA-256 — только после независимой рецензии и утверждения инженером.

    py -I -B tools/etalon_freeze.py --etalon etalon/p0.2.4/etalon_ЭОМ_КЛ_v0.3.json --dry-run
    py -I -B tools/etalon_freeze.py --etalon … --review <рецензия.json> --approved-by "ФИО" --date ДД.ММ.ГГГГ
    py -I -B tools/etalon_freeze.py --etalon … --review-template <файл>   # бланк части Б (позиции для рецензии)

Фиксируется только набор «ИЗМЕРЯЕМЫЕ» с фактами, на которые он ссылается, и SHA-256 исходных документов.

Рецензия (F01) — машиночитаемый файл формата pto-etalon-review/1; перед фиксацией проверяется:
  * SHA-256 эталона в рецензии совпадает с фиксируемым файлом, SHA-256 каждого источника — с эталоном;
  * часть А (слепая) приложена, её SHA-256 совпадает, она заполнена (документы со страницами);
  * рецензент указан и не является разработчиком эталона;
  * КАЖДАЯ измеряемая позиция (positions()) имеет статус «верно» или «неверно» (не «не_проверено»);
  * каждое «неверно» разобрано в «расхождения», все расхождения закрыты; «ошибка_эталона» блокирует фиксацию —
    сначала новая версия эталона;
  * утверждение инженера («утверждено», имя, дата) совпадает с --approved-by и --date.
Имена — текстовые поля: аутентификация личности и электронная подпись НЕ выполняются (так и записывается в манифест).
Зафиксированный файл не перезаписывается."""
import argparse, hashlib, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REVIEW_FORMAT = "pto-etalon-review/1"
STATUSES = ("верно", "неверно", "не_проверено")
DISPOSITIONS = ("ошибка_эталона", "ошибка_рецензента", "спорный_вопрос")
DEVELOPER = ("claude", "клод", "разработчик")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def measurable(e):
    ms = e["строки"]["ИЗМЕРЯЕМЫЕ"]
    text = json.dumps(ms, ensure_ascii=False)
    used = sorted(set(re.findall(r"Ф-[\wА-Яа-я.]+", text)) | {f for d in e["логические_документы"] for f in d["факты"]})
    facts = [f for f in e["факты"] if f["id"] in used]
    return {"format": "pto-etalon-frozen/1", "эталон_версия": e["версия"], "источники": e["источники"],
            "логические_документы": e["логические_документы"], "факты": facts, "ИЗМЕРЯЕМЫЕ": ms,
            "не_входит": "УСЛОВНЫЕ, ВНЕ_ПРОФИЛЯ — до решения вопросов и новой версии"}


def positions(e):
    """Измеряемые позиции, которые рецензент обязан закрыть: id -> (что проверить, где)."""
    m = measurable(e)
    out = {}
    for f in m["факты"]:
        out[f"Ф:{f['id']}"] = (f["что"], f"{f['источник']} [{f['способ']}]")
    for d in m["логические_документы"]:
        out[f"Д:{d['lineage_key']}"] = (f"страницы {d['страницы']}, вид «{d['вид']}»"
                                        + (f", № {d['номер']}" if d.get("номер") else "")
                                        + (f", дата {d['дата']}" if d.get("дата") else ""), f"S-КОМПЛ стр. {d['страницы']}")
    ms = m["ИЗМЕРЯЕМЫЕ"]
    pages = {d["lineage_key"]: d["страницы"] for d in m["логические_документы"]}

    def where(text):
        keys = set(re.findall(r"[А-ЯЁA-Z]+(?:-[А-ЯЁA-Z0-9]+)+", text))
        if "АОСР-1…АОСР-6" in text:
            keys |= {f"АОСР-{i}" for i in range(1, 7)}
        hit = sorted((k for k in keys if k in pages), key=lambda k: list(pages).index(k))
        return "; ".join(f"{k}: S-КОМПЛ стр. {pages[k]}" for k in hit) or "S-РД, S-СМЕТА, S-6212, S-ПЛАН (вид документов)"
    for i, x in enumerate(ms["идентификация_документов"], 1):
        out[f"И:{i}"] = (f"{x['lineage_key']}: {x['ожидается']}", where(x["lineage_key"]))
    for x in ms["связи_документ_строка"]:
        out[f"С:{x['row']}={x['документ']}"] = (x["ожидается"], where(x["документ"]))
    for i, x in enumerate(ms["требуемость_и_замечания"], 1):
        out[f"П:{i}"] = (f"{x['проверка']} — {x['почему']}", "итог по комплекту")
    return out


def review_template(e, etalon_sha):
    pos = positions(e)
    return {"format": REVIEW_FORMAT,
            "назначение": "часть Б — заполняется ПОСЛЕ сдачи части А; по каждой позиции: верно / неверно / не_проверено",
            "эталон": {"файл": "", "sha256": etalon_sha, "версия": e["версия"]},
            "источники_проверены": [{"id": s["id"], "sha256_у_рецензента": ""} for s in e["источники"] if s.get("sha256")],
            "рецензент": {"имя": "", "организация": "", "не_разработчик_эталона": False},
            "часть_А": {"файл": "", "sha256": "", "сдана": "", "до_открытия_эталона": False},
            "позиции": [{"id": k, "что_проверить": v[0], "где": v[1], "статус": "не_проверено", "как_прочитано": "",
                         "страница": ""} for k, v in pos.items()],
            "расхождения": [],
            "утверждение_инженера": {"имя": "", "дата": "", "решение": "", "примечание": ""},
            "о_подписи": "имена — текстовые поля; электронной подписью и аутентификацией не являются"}


def check_review(e, etalon_path, review_path, approved_by, date):
    """-> (ошибки, сведения для манифеста)."""
    errs = []
    raw = review_path.read_bytes()
    try:
        r = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ["рецензия не является JSON формата " + REVIEW_FORMAT + " (пустой или произвольный текст не принимается)"], {}
    if not isinstance(r, dict) or r.get("format") != REVIEW_FORMAT:
        return [f"рецензия: формат «{r.get('format') if isinstance(r, dict) else '?'}», нужен {REVIEW_FORMAT}"], {}
    esha = sha(etalon_path.read_bytes())
    if (r.get("эталон") or {}).get("sha256") != esha:
        errs.append("SHA-256 эталона в рецензии не совпадает с фиксируемым файлом — рецензия относится к другой версии")
    have = {s.get("id"): s.get("sha256_у_рецензента") for s in r.get("источники_проверены") or []}
    for s in e["источники"]:
        if s.get("sha256") and have.get(s["id"]) != s["sha256"]:
            errs.append(f"источник {s['id']}: SHA-256 у рецензента не указан или не совпадает с эталоном")
    rv = r.get("рецензент") or {}
    name = (rv.get("имя") or "").strip()
    if not name:
        errs.append("рецензент не указан")
    if not rv.get("не_разработчик_эталона") or any(x in name.casefold() for x in DEVELOPER):
        errs.append("рецензент должен быть независим от разработчика эталона")
    pa = r.get("часть_А") or {}
    a_sha = ""
    if not pa.get("файл"):
        errs.append("часть А (слепая) не приложена")
    else:
        ap = (review_path.parent / pa["файл"])
        if not ap.is_file():
            errs.append(f"файл части А не найден: {pa['файл']}")
        else:
            a_sha = sha(ap.read_bytes())
            if pa.get("sha256") != a_sha:
                errs.append("SHA-256 части А не совпадает с указанным в рецензии")
            try:
                a = json.loads(ap.read_text(encoding="utf-8"))
                docs = [d for d in a.get("логические_документы_сводного_PDF", []) if (d.get("страницы") or "").strip()
                        and (d.get("вид") or "").strip()]
                if a.get("format") != "pto-etalon-review-A/1" or not docs or not (a.get("рецензент") or "").strip():
                    errs.append("часть А не заполнена (нужны рецензент и документы сводного PDF со страницами и видом)")
            except (ValueError, UnicodeDecodeError):
                errs.append("часть А не является JSON формы pto-etalon-review-A/1")
        if not pa.get("до_открытия_эталона") or not (pa.get("сдана") or "").strip():
            errs.append("часть А должна быть сдана (дата) до открытия эталона — отметка рецензента")
    pos = positions(e)
    got = {p.get("id"): p for p in r.get("позиции") or []}
    missing = [k for k in pos if k not in got]
    if missing:
        errs.append(f"не все измеряемые позиции в рецензии: нет {len(missing)} (напр. {missing[0]})")
    open_ = [k for k in pos if k in got and got[k].get("статус") not in ("верно", "неверно")]
    if open_:
        errs.append(f"позиции не проверены: {len(open_)} (напр. {open_[0]})")
    wrong = [k for k in pos if k in got and got[k].get("статус") == "неверно"]
    disc = {d.get("id"): d for d in r.get("расхождения") or []}
    for k in wrong:
        d = disc.get(k)
        if not d:
            errs.append(f"расхождение по {k} не разобрано")
        elif d.get("разбор") not in DISPOSITIONS or not d.get("закрыто") or not (d.get("решение") or "").strip():
            errs.append(f"расхождение по {k}: нужен разбор ({'/'.join(DISPOSITIONS)}), решение и отметка «закрыто»")
        elif d["разбор"] == "ошибка_эталона":
            errs.append(f"{k}: ошибка эталона — сначала новая версия эталона, затем новая рецензия")
        elif d["разбор"] == "спорный_вопрос":
            errs.append(f"{k}: спорный вопрос в измеряемой позиции — перенести позицию в УСЛОВНЫЕ новой версией эталона")
    ai = r.get("утверждение_инженера") or {}
    if ai.get("решение") != "утверждено" or not (ai.get("имя") or "").strip() or not (ai.get("дата") or "").strip():
        errs.append("нет утверждения инженера (решение «утверждено», имя, дата)")
    elif ai["имя"].strip() != approved_by.strip() or ai["дата"].strip() != date.strip():
        errs.append("--approved-by/--date не совпадают с утверждением инженера в рецензии")
    if name and name.casefold() == (ai.get("имя") or "").strip().casefold():
        errs.append("рецензент и утверждающий инженер — одно лицо: нужна независимая рецензия")
    info = {"рецензия_sha256": sha(raw), "часть_А_sha256": a_sha, "эталон_sha256": esha, "рецензент": name,
            "позиций_проверено": len(pos), "из_них_неверно_разобрано": len(wrong),
            "источники_sha256": {s["id"]: s["sha256"] for s in e["источники"] if s.get("sha256")}}
    return errs, info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--etalon", required=True)
    ap.add_argument("--approved-by", default="")
    ap.add_argument("--date", default="")
    ap.add_argument("--review", default="", help="рецензия pto-etalon-review/1 (часть А приложена, часть Б заполнена)")
    ap.add_argument("--review-template", default="", help="записать бланк части Б для этого эталона")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    src = Path(a.etalon)
    e = json.loads(src.read_text(encoding="utf-8"))
    part = measurable(e)
    part["эталон_sha256"] = sha(src.read_bytes())
    body = json.dumps(part, ensure_ascii=False, indent=1, sort_keys=True)
    msha = sha(body.encode("utf-8"))
    info = {"эталон": src.name, "фактов": len(part["факты"]), "документов": len(part["логические_документы"]),
            "позиций_для_рецензии": len(positions(e)), "sha256_измеряемой_части": msha}
    if a.review_template:
        Path(a.review_template).write_text(json.dumps(review_template(e, part["эталон_sha256"]), ensure_ascii=False,
                                                      indent=1) + "\n", encoding="utf-8")
        print(json.dumps({**info, "бланк": a.review_template}, ensure_ascii=False, indent=1))
        return 0
    if a.dry_run or not (a.approved_by and a.date and a.review):
        info["записано"] = False
        info["почему"] = "пробный прогон" if a.dry_run else "нужны --review, --approved-by и --date"
        print(json.dumps(info, ensure_ascii=False, indent=1))
        return 0 if a.dry_run else 2
    rv = Path(a.review)
    if not rv.is_file():
        print(f"файл рецензии не найден: {rv}", file=sys.stderr)
        return 2
    errs, rinfo = check_review(e, src, rv, a.approved_by, a.date)
    if errs:
        print(json.dumps({**info, "записано": False, "фиксация_запрещена": errs}, ensure_ascii=False, indent=1))
        return 2
    out = src.parent / "frozen" / f"measurable_v{e['версия']}.json"
    if out.exists():
        print(f"уже зафиксировано: {out} — новая фиксация только новой версией эталона", file=sys.stderr)
        return 2
    out.parent.mkdir(exist_ok=True)
    out.write_text(body + "\n", encoding="utf-8")
    manifest = {"файл": out.name, "sha256_содержимого": msha, "sha256_файла": sha(out.read_bytes()),
                "утвердил": a.approved_by, "дата": a.date, "рецензия": rv.name, **rinfo,
                "о_подписи": "имена — текстовые поля; аутентификация и электронная подпись не выполнялись"}
    (out.parent / f"measurable_v{e['версия']}.sha256.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({**info, "записано": True, **manifest}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
