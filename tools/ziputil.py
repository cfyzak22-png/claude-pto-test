"""ZIP для независимой приёмки: упаковка с UTF-8 именами и безопасная распаковка (только стандартная библиотека).

Имена с кириллицей:
  * при упаковке zipfile записывает не-ASCII имена в UTF-8 и ставит флаг 0x800 (проверяется — utf8_flags_ok);
  * при распаковке имя без флага 0x800 zipfile декодирует как CP437; архивы, созданные «Проводником» Windows
    с русской локалью, хранят такие имена в CP866 — они перекодируются (CP437 → байты → CP866);
  * имена с «..», абсолютные, с буквой диска, с управляющими символами или повторяющиеся после
    перекодировки — отказ (ничего не распаковывается)."""
import os, unicodedata, zipfile
from pathlib import Path, PurePosixPath

UTF8_FLAG = 0x800


def entry_name(info):
    """Имя элемента архива в Юникоде с учётом флага 0x800."""
    if info.flag_bits & UTF8_FLAG:
        return info.filename
    try:
        raw = info.filename.encode("cp437")
    except UnicodeEncodeError:
        return info.filename
    if raw.isascii():
        return info.filename
    try:
        return raw.decode("utf-8")  # UTF-8 без флага (некоторые архиваторы)
    except UnicodeDecodeError:
        return raw.decode("cp866")


def _safe_rel(name):
    n = name.replace("\\", "/")
    if not n or n.startswith("/") or (len(n) > 1 and n[1] == ":") or any(ord(c) < 32 for c in n):
        raise ValueError(f"недопустимое имя в архиве: {name!r}")
    parts = PurePosixPath(n).parts
    if any(p in ("..", "") for p in parts):
        raise ValueError(f"недопустимое имя в архиве (выход за папку): {name!r}")
    return parts


def safe_extract(zip_path, dest):
    """Распаковать в пустую папку dest. -> {имя: путь}. Ошибка — без частичной распаковки."""
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise ValueError(f"папка распаковки не пуста: {dest}")
    plan, seen = [], set()
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = unicodedata.normalize("NFC", entry_name(info))
            parts = _safe_rel(name)
            key = "/".join(parts).lower()
            if key in seen:
                raise ValueError(f"повторяющееся имя в архиве: {name!r}")
            seen.add(key)
            plan.append((info, name, parts))
        dest.mkdir(parents=True, exist_ok=True)
        out = {}
        for info, name, parts in plan:
            target = dest.joinpath(*parts)
            if not str(target.resolve()).startswith(str(dest.resolve()) + os.sep):
                raise ValueError(f"недопустимое имя в архиве (выход за папку): {name!r}")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as dst:
                while chunk := src.read(1 << 20):
                    dst.write(chunk)
            out[name.rstrip("/")] = target
    return out


def utf8_flags_ok(zip_path):
    """-> список не-ASCII имён без флага UTF-8 (пустой — всё в порядке)."""
    with zipfile.ZipFile(zip_path) as z:
        return [i.filename for i in z.infolist() if not i.filename.isascii() and not i.flag_bits & UTF8_FLAG]
