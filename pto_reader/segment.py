"""Разделение файла на логические документы и определение вида.

Вид страницы определяется по содержанию (не по имени файла) и по СТРУКТУРЕ реальных форм, а не по первым строкам
страницы (P1-MVP.4, пилот № 1):
  * АОСР по форме 344/пр — заголовок «АКТ освидетельствования скрытых работ» идёт после длинной шапки реквизитов
    (объект, застройщик, лица…); заголовком считается строка, которая начинается с этих слов и стоит раньше пунктов
    акта (упоминание акта в тексте другого акта — не заголовок);
  * документы качества — заголовок за логотипами и названием системы сертификации (первые ~20 строк) или, если
    заголовок на скане не читается, совокупность разделов формы («орган по сертификации», «продукция»,
    «изготовитель», «срок действия»…) — не меньше четырёх;
  * исполнительная схема — название в штампе чертежа (внизу листа) вместе с признаками штампа;
  * письмо — «Исх./Исходящий» и обращение «Уважаемый…» или «В ответ на…» (номер может быть рукописным и не читаться);
    «информационное письмо» — по заголовку;
  * лист проекта — шифр «NN-NN-…» или «NNN-NN-…» (123-45-ЭОМ) вместе с признаками комплекта РД.
Продолжение присоединяется к своему документу: АОСР — по признакам пунктов акта; лист проекта — к проекту того же
файла (шифр или «лист» в штампе); страница без признаков нового документа сразу за письмом — к письму.
Страница без достаточных признаков — отдельный документ «не_установлено» (вид не угадывается)."""
import re

# признаки — по нормализованному тексту (регистр, ё, пробелы); OCR-варианты латиницы учитываются через fold()
START = [
    ("АОСР", r"акт\s+освидетельствования\s+скрытых\s+работ"),
    ("сертификат", r"сертификат\s+соответствия"),
    ("декларация", r"декларация\s+о\s+соответствии"),
    ("исполнительная схема", r"исполнительная\s+схема\s*№"),
    # «№» OCR читает как «N», «Ne», «N2», «N°»; номер и «от» — допускается латиница (после fold)
    # OCR ставит запятую вместо точки («Исх, №»)
    ("письмо", r"исх[.,]?\s*(?:№|n[eе°º2o]?)\s*\S+\s+от\s+\d"),
]
AOSR_CONT = r"произвели\s+осмотр\s+работ|составили\s+настоящий\s+акт|разрешается\s+производство\s+последующих\s+работ"
AOSR_ITEM = r"^\s*[1-7]\s*\.\s*(к\s+освидетельствованию|работы\s+выполнены|при\s+выполнении|предъявлены|даты|разрешается)"
# шифр проекта: 2–4 цифры, 2–4 цифры, буквенная марка (12-34-ЭС, 123-45-ЭОМ, 0457-21-КЖ); не часть длинного номера
CODE = r"(?<![\w.\-])\d{2,4}-\d{2,4}-[А-ЯA-Z]{1,6}(?![\w])"
PROJECT_SIGN = r"\bлист\b|\bлистов\b|рабочая\s+документация|проектная\s+документация|общие\s+данные|ведомость\s+(рабочих\s+)?чертежей"
QD_SECTIONS = ("органпосертификации", "продукция", "изготовитель", "заявитель", "срокдействия",
               "соответствуеттребованиям", "наосновании", "кодтнвэд")
STAMP = r"\bстадия\b|изм\.?\s*кол\.?\s*уч|\bлистов\b"
LETTER_OUT = r"^\W*(исх(одящ|одн|\.|\b)|исх\s)"
LETTER_IN = r"в\s+ответ\s+на|уважаем(ый|ая|ые)"
LETTER_MAX_PAGES = 12
LAT2CYR = str.maketrans("abcehkmoptxyABCEHKMOPTXY", "авсенкмортхуАВСЕНКМОРТХУ")


def norm(s):
    return re.sub(r"\s+", " ", (s or "").replace("ё", "е").replace("Ё", "Е")).strip()


def fold(s):
    """Сравнение без учёта начертания латиница/кириллица, регистра и пробелов (для OCR)."""
    return re.sub(r"[\s ]+", "", norm(s).translate(LAT2CYR).casefold())


def _txt(lines):
    h = norm(" ".join(l["text"] for l in lines))
    return h.casefold(), h.translate(LAT2CYR).casefold()


def _texts(page):
    return [l.get("text") or "" for l in page["lines"]]


def _heading(text, phrase):
    """Строка — заголовок с этой фразой: фраза есть (без учёта пробелов и начертания), строка короткая или набрана
    прописными (у заголовков сертификатов: «СЕРТИФИКАТ СООТВЕТСТВИЯ», «gp, СЕРТИФИ КАТ СООТВЕТСТВИЯ»)."""
    if phrase not in fold(text):
        return False
    letters = [c for c in text if c.isalpha()]
    upper = sum(1 for c in letters if c.isupper()) / len(letters) if letters else 0
    return len(text.strip()) <= 45 or upper >= 0.6


def _aosr_title(texts):
    """Индекс строки-заголовка АОСР: строка начинается словами «акт освидетельствования скрытых работ» (или «АКТ» и
    следующая строка — «освидетельствования скрытых работ») и стоит раньше пунктов и оборотов самого акта."""
    for i, t in enumerate(texts):
        low = norm(t).casefold()
        if re.search(AOSR_CONT, low) or re.match(AOSR_ITEM, low):
            return None          # начались пункты акта — дальше только упоминания
        if re.match(r"^\W*акт\s+освидетельствования\s+скрытых\s+работ", low):
            return i
        if re.fullmatch(r"\W*акт\W*", low) and i + 1 < len(texts) and \
                re.match(r"^\W*освидетельствования\s+скрытых\s+работ", norm(texts[i + 1]).casefold()):
            return i
    return None


def page_kind(page):
    """-> (вид | None, «начало» | «продолжение» | None). Порядок важен: начало АОСР, продолжение АОСР (его пункты
    упоминают «исполнительная схема №», «декларация о соответствии», другие акты — это не начало другого документа),
    затем заголовочные документы, затем лист проекта."""
    texts = _texts(page)
    if not any(t.strip() for t in texts):
        return None, None
    # прежний признак (заголовок внутри строки в первых 12 строках) — только до начала пунктов и оборотов акта
    head = []
    for l in page["lines"][:12]:
        low = norm(l["text"]).casefold()
        if re.search(AOSR_CONT, low) or re.match(AOSR_ITEM, low):
            break
        head.append(l)
    if _aosr_title(texts) is not None or any(re.search(START[0][1], t) for t in _txt(head)):
        return "АОСР", "начало"
    whole = _txt(page["lines"])
    if any(re.search(AOSR_CONT, t) for t in whole):
        return "АОСР", "продолжение"
    top = texts[:20]
    if any(fold(t) == "информационноеписьмо" or _heading(t, "информационноеписьмо") for t in top):
        return "письмо", "начало"
    for kind, phrase in (("декларация", "декларацияосоответствии"), ("сертификат", "сертификатсоответствия")):
        if any(_heading(t, phrase) for t in top):
            return kind, "начало"
    t4 = _txt(page["lines"][:4])
    for kind, rx in START[3:]:
        if any(re.search(rx, t) for t in (t4 if kind != "письмо" else _txt(page["lines"][:6]))):
            return kind, "начало"
    # исполнительная схема: название в штампе
    folded_all = fold(" ".join(texts))
    if "исполнительнаясхема№" in folded_all and re.search(STAMP, whole[0]):
        return "исполнительная схема", "начало"
    # письмо: исходящие реквизиты и обращение / «в ответ на»
    if any(re.match(LETTER_OUT, norm(t).casefold()) for t in texts[:30]) and re.search(LETTER_IN, whole[0]):
        return "письмо", "начало"
    # документ качества по разделам формы (заголовок на скане не прочитан)
    sec = sum(1 for s in QD_SECTIONS if s in folded_all)
    if sec >= 4:
        kind = "декларация" if ("декларац" in folded_all and "заявляет" in folded_all) else "сертификат"
        return kind, "начало"
    w = whole[0]
    if re.search(CODE, " ".join(texts)) and re.search(PROJECT_SIGN, w):
        return "РД", "начало"
    return None, None


def _codes(page):
    return set(re.findall(CODE, " ".join(_texts(page))))


def segment(file_rel, pages, xlsx=False):
    """-> [{"файл", "страницы": [с, по], "тип", "уверенность", "признак", "pages": [...]}]."""
    if xlsx:
        return [{"файл": file_rel, "страницы": [pages[0]["page"], pages[-1]["page"]], "тип": "смета" if _is_estimate(pages)
                 else None, "уверенность": "высокая" if _is_estimate(pages) else "низкая", "признак": "таблица XLSX",
                 "pages": pages}]
    docs = []
    for p in pages:
        if p.get("error"):
            docs.append({"файл": file_rel, "страницы": [p["page"], p["page"]], "тип": None, "уверенность": "нет",
                         "признак": p["error"], "pages": [p]})
            continue
        kind, role = page_kind(p)
        prev = docs[-1] if docs else None
        if role == "продолжение" and prev and prev["тип"] == "АОСР" and len(prev["pages"]) < 3:
            prev["pages"].append(p)
            prev["страницы"][1] = p["page"]
            continue
        if prev and prev["тип"] == "РД" and kind in ("РД", None) and p["lines"]:
            # лист того же проекта: тот же шифр или штамп «лист» без признаков другого документа
            same = bool(_codes(p) & prev.setdefault("_codes", set())) or \
                re.search(r"\bлист\b", _txt(p["lines"])[0]) is not None
            if kind == "РД" or same:
                prev["pages"].append(p)
                prev["страницы"][1] = p["page"]
                prev["_codes"] |= _codes(p)
                continue
        if kind is None and prev and prev["тип"] == "письмо" and p["lines"] and len(prev["pages"]) < LETTER_MAX_PAGES:
            prev["pages"].append(p)
            prev["страницы"][1] = p["page"]
            prev["признак"] += "; продолжение — страницы без признаков нового документа"
            continue
        conf = ("высокая" if role == "начало" and p["method"] in ("текстовый_слой", "docx") else
                ("средняя" if kind else "нет"))
        why = (f"{role or 'признаков вида нет'} ({p['method']})" if p["lines"] else
               f"текст страницы не прочитан ({p['method']})")
        d = {"файл": file_rel, "страницы": [p["page"], p["page"]], "тип": kind, "уверенность": conf, "признак": why,
             "pages": [p]}
        if kind == "РД":
            d["_codes"] = _codes(p)
        docs.append(d)
    for d in docs:
        d.pop("_codes", None)
    return docs


def _is_estimate(pages):
    t = norm(" ".join(l["text"] for p in pages for l in p["lines"][:6])).casefold()
    return bool(re.search(r"сметн|смета|лср", t))
