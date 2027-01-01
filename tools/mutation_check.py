#!/usr/bin/env python3
"""Мутационная проверка тестов P0.1, P0.2.1 и P0.2.2: в ВРЕМЕННОЙ копии проекта намеренно вносится дефект в ключевой механизм,
затем запускается набор тестов. Мутация «поймана», если хотя бы один тест упал. Рабочий код не изменяется.

    python -I -B tools/mutation_check.py --out test_results/p0.1/mutation_check.json"""
import argparse, json, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

MUTATIONS = [
    ("М01 ворота: расхождение при F1", "pto_core/gates.py",
     'if Fmin < 2:\n        base_ok = False', 'if Fmin < 1:\n        base_ok = False'),
    ("М02 якорь включает значение (дефект R2)", "pto_core/findings.py",
     'akey, rkey, anchor = anchor_keys(p["anchor"])',
     'akey, rkey, anchor = anchor_keys({**p["anchor"], "ctx": p["anchor"].get("ctx", "") + p.get("title", "")})'),
    ("М03 сравнение без учёта периода", "pto_core/crosscheck.py",
     'if per and (a["scope"]', 'if False and (a["scope"]'),
    ("М04 неполные согласования отменяют расхождение", "pto_core/gates.py",
     'if len(facts) >= 2 and base_ok and diff[0] == "РАЗЛИЧНО":', 'if False:'),
    ("М05 нет сверки дословных написаний", "pto_core/normalize.py",
     'sa, sb = strip_separators(a), strip_separators(b)', 'return []\n    sa, sb = strip_separators(a), strip_separators(b)'),
    ("М06 нет исключения для обозначений (5х240, Ø160мм)", "pto_core/rules.py",
     'if prev and (re.match(f"[{L}]", prev) or prev in "хx×*Ø∅⌀/-–—_"):', 'if False:'),
    ("М07 проверка журнала без повторного применения", "pto_core/store.py",
     'if a != b:\n                    res["состояние_совпадает_с_журналом"] = False', 'if False:\n                    res["состояние_совпадает_с_журналом"] = False'),
    ("М08 отсутствие без проверки покрытия", "pto_core/coverage.py",
     'fc = store.get("field_cov", f"{dv}|{field}")', 'return True, ""\n    fc = None'),
    ("М09 оценка: неразмеченные считаются FP", "pto_core/scoring.py",
     'fp, over, wrong = len(fp_ids), len(over_ids - fp_ids), len(res["неверный_класс"])',
     'fp, over, wrong = len(fp_ids) + len(res["неразмечено_в_02_р1"]), len(over_ids - fp_ids), len(res["неверный_класс"])'),
    ("М10 нормализация кода без похожих символов", "pto_core/normalize.py",
     '    c = _FOLD.get(c, c)\n', ''),
    ("М11 F по заявлению источника (повышение)", "pto_core/facts.py",
     'if f.get("F") is not None and int(f["F"]) < F:', 'if f.get("F") is not None:'),
    ("М12 перестановка страниц создаёт новую версию", "pto_core/intake.py",
     'if cur and cur["content_fp"] == content_fp:', 'if False:'),
    ("М13 очередь не создаётся при неоднозначности", "pto_core/findings.py",
     'provisional = bool(cands) or len(target_ids) > 1', 'provisional = False'),
    ("М14 правила кириллицы/латиницы по OCR", "pto_core/rules.py",
     'RELIABLE_CHARS = ("docx_родной", "текстовый_слой", "человек")',
     'RELIABLE_CHARS = ("docx_родной", "текстовый_слой", "человек", "ocr")'),
    ("М15 допуск без подтверждения цитаты", "pto_core/gates.py",
     'if f and not fact_quote_ok(store, f):', 'if False:'),
    ("М16 L2 без основания связи", "pto_core/facts.py",
     'if link == 2 and f.get("link_basis") not in LINK_BASES:', 'if False:'),
    ("М17 «устранено» без надёжного чтения поля в новой версии", "pto_core/resolution.py",
     'and fields_compatible(fld, f["field_path"]) and f["F"] >= RELIABLE_F]', 'and fields_compatible(fld, f["field_path"])]'),
    ("М18 различие свободного текста считается расхождением", "pto_core/normalize.py",
     'return "НЕИЗВЕСТНО", "свободный текст различается; эквивалентность смысла не установлена"',
     'return "РАЗЛИЧНО", ""'),
    # P0.1-FIX: дефекты D01–D05 независимого аудита и противоречивый эталон
    ("М19 D01: равные значения принимаются как расхождение", "pto_core/gates.py",
     'if diff[0] == "РАВНО":', 'if False:'),
    ("М20 D01: различие ядром не проверяется", "pto_core/gates.py",
     'if diff[0] != "РАЗЛИЧНО":', 'if False:'),
    ("М21 D02: факт принимает доказательство другого документа", "pto_core/facts.py",
     'if e["docversion_id"] != dv:', 'if False:'),
    ("М22 D02: F учитывает доказательство другого документа", "pto_core/facts.py",
     'if fact_dv is not None and e["docversion_id"] != fact_dv:', 'if False:'),
    ("М23 D02: страница вне документа принимается", "pto_core/facts.py",
     'if counts and pg > min(counts):', 'if False:'),
    ("М24 D03: класс не учитывается в TP", "pto_core/scoring.py",
     'if i["раздел_02"] == 1 and i["класс"] == g["expected_class"]]', 'if i["раздел_02"] == 1]'),
    ("М25 D04: закрытие по одному чтению (F1) — порог resolution.py (P0.2.4: findings.field_checked не вызывается)", "pto_core/resolution.py",
     'RELIABLE_F = 2', 'RELIABLE_F = 1'),
    ("М26 D05: уровень вывода берётся из предложения агента", "pto_core/gates.py",
     'if p.get("rule", "").startswith(AGENT_RULE_PREFIXES) or c != "C-det":',
     'if c not in ("C-det", "C1", "C2", "C3"):'),
    ("М27 противоречивый эталон даёт расхождение", "pto_core/crosscheck.py",
     'if diffs and not eqs and ref_conflict:', 'if False:'),
    # P0.1-FIX2: N01–N05 независимого аудита 2 и обходы, найденные самопроверкой
    ("М28 N01: решение действует для любого наблюдения", "pto_core/gates.py",
     'return bool(row) and row["material_fp"] == fp', 'return bool(row)'),
    ("М29 N02: документы якоря не сверяются с фактами", "pto_core/findings.py",
     'if docs != fdocs:', 'if False:'),
    ("М30 N02: поле якоря не сверяется с фактами", "pto_core/findings.py",
     'if it.get("field") and not any(fields_compatible(it["field"], f["field_path"]) for f in frows):', 'if False:'),
    ("М31 N03: сопоставление не однозначное", "pto_core/scoring.py",
     'tp_map = _max_matching(good)', 'tp_map = {g: c[0] for g, c in good.items() if c}'),
    ("М32 N03: одинаковые условия эталона допускаются", "pto_core/scoring.py",
     'if m in masks:', 'if False:'),
    ("М33 N04: зона доказательства не сверяется с блоком", "pto_core/facts.py",
     'if (e.get("zone") or "") != (tb["zone"] or ""):', 'if False:'),
    ("М34 N05: метод доказательства не сверяется с блоком", "pto_core/facts.py",
     'if e["method"] != tb["method"]:', 'if False:'),
    # М35/М36 перенацелены в P0.2.1: независимость и видимость вычисляются по происхождению (provenance.py)
    ("М35 N05/P0.2.1: независимость без учёта инструмента (повтор одного чтения)", "pto_core/provenance.py",
     'if norm_tool(a["tool"]) == norm_tool(b["tool"]):', 'if False:'),
    ("М36 S01/P0.2.1: отметка ВИДИМОСТЬ_ПРОВЕРЕНА даёт F2", "pto_core/provenance.py",
     '    if not tb["reader_run_id"]:\n        return 1',
     '    if "ВИДИМОСТЬ_ПРОВЕРЕНА" in flags:\n        return 2\n    if not tb["reader_run_id"]:\n        return 1'),
    ("М37 S02: цитата вне текстового блока принимается", "pto_core/facts.py",
     'if not e.get("quote_raw") or e["quote_raw"] not in tb["text_raw"]:', 'if False:'),
    ("М38 S: самопроверка автора допускается", "pto_core/findings.py",
     'if run and run["actor"] == actor:', 'if False:'),
    ("М39 S: факты разных объектов в одном предложении", "pto_core/findings.py",
     'if len(vals) > 1:', 'if False:'),
    ("М40 S04: значение исправления другого объекта", "pto_core/findings.py",
     'if (it.get("subject") and f["subject_key"] != it["subject"]) or',
     'if False and (it.get("subject") and f["subject_key"] != it["subject"]) and'),
    ("М41 S: факт устаревшей версии в предложении", "pto_core/findings.py",
     'if f["current_dv"] != f["docversion_id"]:', 'if False:'),
    # P0.1-FIX3: A01 (закрытие без доказательства устранения), A02 (исправление после проверки)
    ("М42 A01: закрытие без повторной проверки причины", "pto_core/findings.py",
     'verdict, why = verify(store, iss, anchor)', 'verdict, why = "УСТРАНЕНО", "мутация"'),
    ("М43 A01: недоказанное устранение считается устранением", "pto_core/findings.py",
     'st = "требует_повторной_проверки"', 'st = "устранено" if changed else "не_воспроизводится"'),
    ("М44 A01: текстовое правило в том же месте не перепроверяется", "pto_core/resolution.py",
     'if ctx0 in hits:', 'if False:'),
    ("М45 A01: противоречивый эталон доказывает устранение", "pto_core/resolution.py",
     'if comparable(a, b)[0] and compare(a["value_type"], a, b)[0] == "РАЗЛИЧНО":\n            return "НЕ_ДОКАЗАНО"',
     'if False:\n            return "НЕ_ДОКАЗАНО"'),
    ("М46 A01: ненадёжный эталон доказывает устранение", "pto_core/resolution.py",
     'if any(r["F"] < RELIABLE_F for r in refs):', 'if False:'),
    ("М47 A02: изменённое исправление не перепроверяется", "pto_core/gates.py",
     'if needs_review and rv_ok and rv["verdict"] == "НЕ_ОПРОВЕРГНУТО" and not rv_fix_ok:', 'if False:'),
    ("М48 A02: отпечаток исправления не учитывается", "pto_core/gates.py",
     'return bool(row) and row["fix_fp"] == ffp', 'return bool(row)'),
    ("М49 A02: решение инженера не привязано к исправлению", "pto_core/gates.py",
     'if issue["priority"] == "критическое" and dc_ok and dc["action"] == "ПОДТВЕРЖДЕНО" and not dc_fix_ok:', 'if False:'),
    # P0.1-final: закрытие Q_RD_CHANGE без действующих согласований
    ("М50 Q_RD_CHANGE: пустой список согласований закрывает вопрос", "pto_core/resolution.py",
     'if not approved:', 'if False:'),
    ("М51 Q_RD_CHANGE: отказ/отложено считаются согласованием", "pto_core/resolution.py",
     'approved = [it for it in items if it["decision"] in APPROVED_DECISIONS]', 'approved = list(items)'),
    # P0.2.1: происхождение данных, независимость F2, привязка доказательств, роли, миграция, ZIP
    ("М52 независимость без учёта источника чтения (два OCR)", "pto_core/provenance.py",
     'if a["channel"] == b["channel"]:', 'if False:'),
    ("М53 чтение моделью считается инструментальным", "pto_core/provenance.py",
     'if "model" in (a["kind"], b["kind"]):', 'if False:'),
    ("М54 запуск от агента — инструментальный", "pto_core/provenance.py",
     'kind = "model" if (method in MODEL_METHODS or lrole == "agent") else "instrument"',
     'kind = "model" if method in MODEL_METHODS else "instrument"'),
    ("М55 SHA-256 входа не сверяется с описью", "pto_core/provenance.py",
     'if declared != fv["sha256"]:', 'if False:'),
    ("М56 файл на диске не перехешируется", "pto_core/provenance.py",
     'if not disk.is_file() or sha256_file(disk) != fv["sha256"]:', 'if False:'),
    ("М57 запуск по другому файлу принимается", "pto_core/provenance.py",
     '    if not doc_pages(store, dv, run):\n        raise', '    if False:\n        raise'),
    ("М58 отпечаток привязки не перепроверяется", "pto_core/provenance.py",
     'if e.get("binding_sha") != binding_sha(store, e):', 'if False:'),
    ("М59 сверка «человек» без роли инженера", "pto_core/provenance.py",
     '        if role_of(store, vb) != "engineer":\n            raise', '        if False:\n            raise'),
    ("М60 Review без роли критика", "pto_core/findings.py",
     'require(store, actor, ("critic",), "Review")', 'pass'),
    ("М61 Decision без роли инженера", "pto_core/findings.py",
     'require(store, actor, ("engineer",), "Decision")', 'pass'),
    ("М62 роль назначает не инженер", "pto_core/roles.py",
     'require(store, by, ("engineer",), "назначение роли")', 'pass'),
    ("М63 несколько ролей у одного участника", "pto_core/roles.py",
     '    if cur:\n        raise', '    if False:\n        raise'),
    ("М64 заявленный источник не сверяется", "pto_core/provenance.py",
     '        if not ok:\n            raise PtoError(f"доказательство {key}: заявленный источник',
     '        if False:\n            raise PtoError(f"доказательство {key}: заявленный источник'),
    ("М65 расходящееся чтение считается подтверждением", "pto_core/provenance.py",
     'agrees = 1 if norm_ws(blk["text_raw"]) == norm_ws(tb["text_raw"]) else 0', 'agrees = 1'),
    ("М66 копия вывода считается независимым чтением", "pto_core/provenance.py",
     'if a["output_sha256"] == b["output_sha256"]:', 'if False:'),
    ("М67 модель заявлена как OCR", "pto_core/provenance.py",
     'if method not in MODEL_METHODS and MODEL_TOOL_RE.search(tool):', 'if False:'),
    ("М68 миграция без проверки журнала схемы 3", "pto_core/migrate.py",
     'if not pre["целостность_подтверждена"]:', 'if False:'),
    ("М69 миграция изменяет данные схемы 3", "pto_core/migrate.py",
     'w.update("text_block", tb["id"], {"source": "agent"})', 'w.update("text_block", tb["id"], {"source": "agent", "F": 1})'),
    ("М70 отзыв последнего инженера", "pto_core/roles.py",
     '"AND status=\'действует\'")["n"] <= 1:', '"AND status=\'действует\'")["n"] < 1:'),
    ("М71 агент загружает манифест", "pto_core/manifest.py",
     'require(store, actor, ("engineer", "reader"), "загрузка манифеста")',
     'require(store, actor, ("engineer", "reader", "agent"), "загрузка манифеста")'),
    ("М72 пересчёт без переоценки замечаний", "pto_core/findings.py",
     'reevaluate(store, iss["id"], None, "пересчёт уровней F по происхождению")', 'pass'),
    ("М73 ZIP: выход за папку не проверяется", "tools/ziputil.py",
     'if any(p in ("..", "") for p in parts):', 'if False:'),
    ("М74 ZIP: имена CP866 без флага не перекодируются", "tools/ziputil.py",
     '        return raw.decode("cp866")', '        return info.filename'),
    ("М75 база схемы 3 открывается без миграции", "pto_core/store.py",
     'if sv != str(SCHEMA_VERSION):\n            s.close()', 'if False:\n            s.close()'),
    ("М76 читатель вносит факты и сверку «человек»", "pto_core/manifest.py",
     '    if role == "reader":\n', '    if False:\n'),
    # P0.2.2: место чтения с полем (приёмка P0.2.1) и нормативная база
    ("М77 разные подполя одной зоны — одно место", "pto_core/provenance.py",
     '    if a["rf"] == b["rf"]:\n        return True', '    if True:\n        return True'),
    ("М78 чтение зоны с повторяющимся значением указывает на поле", "pto_core/provenance.py",
     '        return _occurrences(value, value_type, r["text"]) == 1', '        return True'),
    ("М79 подтверждение блока чтением другого поля", "pto_core/provenance.py",
     'if field_exact and nf(b["field_path"], b["zone"]) != nf(field_path, zone):', 'if False:'),
    ("М80 цитата норматива без сверки с источником", "pto_core/norms.py",
     'if not t or t not in norm_ws(pg["text"]):', 'if False:'),
    ("М81 вторичный источник подтверждает цитату", "pto_core/norms.py",
     '    if src["kind"] not in VERIFYING:\n        return src["id"], "вторичный_источник"',
     '    if False:\n        return src["id"], "вторичный_источник"'),
    ("М82 изменение распространяется на неперечисленные пункты", "pto_core/norms.py",
     '                if not a:\n                    raise PtoError(f"{what}: пункт не указан в перечне изменяемых',
     '                if False:\n                    raise PtoError(f"{what}: пункт не указан в перечне изменяемых'),
    ("М83 B3 без подтверждённой применимости", "pto_core/norms.py",
     '        if role_of(store, a["confirmed_by"]) == "engineer" and scope in json.loads(a["scope_json"]):',
     '        if True:'),
    ("М84 B3 без совпадения области", "pto_core/norms.py",
     'and scope in json.loads(a["scope_json"]):', ':'),
    ("М85 редакция по первой дате (неоднозначность не видна)", "pto_core/norms.py",
     '    if len({v["id"] for v in chosen.values()}) > 1:', '    if False:'),
    ("М86 документ вне срока действия", "pto_core/norms.py",
     'if (doc["valid_from"] and iso < doc["valid_from"]) or (doc["valid_to"] and iso > doc["valid_to"]):', 'if False:'),
    ("М87 B2 без подтверждённого текста", "pto_core/norms.py",
     '    if v["status"] != "подтверждена":\n        uncs.append', '    if False:\n        uncs.append'),
    ("М88 нормативное основание по названию выше B1", "pto_core/basis.py",
     'if b.get("kind") in NORM_KINDS and lvl > 1:', 'if False:'),
    ("М89 применимость подтверждает не инженер", "pto_core/norms.py",
     'require(store, actor, ("engineer",), "подтверждение применимости норматива")', 'pass'),
    ("М90 пересечение редакций допускается", "pto_core/norms.py",
     'if (not vf or not o[1] or vf <= o[1]) and (not o[0] or not vt or o[0] <= vt):', 'if False:'),
    # М91 перенацелена в P0.2.2n: обязательность — по основанию применения (_obligation), а не по отметке документа
    ("М91 рекомендательный/добровольный документ даёт B3 сам по себе", "pto_core/norms.py",
     'return (doc["force"] == "обязательный"), f"сам документ', 'return True, f"сам документ'),
    ("М92 миграция схемы 4/5 без действующего инженера", "pto_core/migrate.py",
     'if sv != "3" and role_of(s, engineer) != "engineer":', 'if False:'),
    # P0.2.2n: Н01 (полнота пункта), Н02 (реквизиты, документ и редакция источника, обязательность), сверка источников
    ("М93 Н01: подстрока пункта считается полным пунктом", "pto_core/norms.py",
     '        if full_extent(all_text, i, t, clause["no"]):', '        if True:'),
    ("М94 Н01: подпункт после текста не отличается от следующего пункта", "pto_core/norms.py",
     '            return not (g == no or g.startswith(no + "."))', '            return True'),
    ("М95 Н01: текст без номера пункта", "pto_core/norms.py",
     '    if not pat or not re.match(pat, text):\n        return False', '    if not pat:\n        return False'),
    ("М96 Н02: B3 при несверенных реквизитах", "pto_core/norms.py",
     '    if doc["requisites_status"] != "сверены_с_источником":\n        notes.append("B2: реквизиты',
     '    if False:\n        notes.append("B2: реквизиты'),
    ("М97 Н02: источник другого документа", "pto_core/norms.py",
     '        if not linked:\n            raise', '        if False:\n            raise'),
    ("М98 Н02: источник другой редакции (на дату)", "pto_core/norms.py",
     'if ed.startswith("на:") and not _covers(', 'if False and not _covers('),
    ("М99 Н02: договор/проект без ссылки", "pto_core/norms.py",
     'if bt != "сам_документ" and not (d.get("basis_ref") or "").strip():', 'if False:'),
    ("М100 Н02: отсылка к непроверенной норме", "pto_core/norms.py",
     'ok = r["B"] >= 2 and rd["force"] == "обязательный" and rd["requisites_status"] == "сверены_с_источником"',
     'ok = True'),
    ("М101 Н01: цитата основания вне текста пункта", "pto_core/basis.py",
     '            if frag and N.norm_ws(frag) not in N.norm_ws(quote):', '            if False:'),
    ("М102 сверка: замена слова принимается как ошибка OCR", "tools/norm_build.py",
     '    return diff <= 2 and len(a) >= 4', '    return True'),
    ("М103 сверка: лишнее слово официального текста не проверяется", "tools/norm_build.py",
     '            if ctx not in alt_norm:\n                continue', '            continue'),
    ("М104 сверка: второй проход по всей странице", "tools/norm_build.py",
     '    alt = "".join(_word_window(atoks, as0, len(c), sec))',
     '    alt = "".join(w for _, w, _ in atoks)'),
    # P0.2.3: матрица комплектности, электронная форма, сравнение OCR
    ("М105 матрица: правило без условий (название → обязательный акт)", "pto_core/matrix.py",
     'if not conds and not r.get("explicit_only"):', 'if False:'),
    ("М106 матрица: значение по названию считается установленным", "pto_core/matrix.py",
     '        return False, "по названию (предположение)"', '        return True, "по названию (предположение)"'),
    ("М107 матрица: типовые значения без утверждения профиля", "pto_core/matrix.py",
     'if wt_ok and self.mapping:', 'if True:'),
    ("М108 матрица: «не предоставлен» как нарушение", "pto_core/matrix.py",
     'if st == "подтверждено_отсутствие" and B >= 3 and r["confidence"] == "высокая":',
     'if st in ("подтверждено_отсутствие", "не_предоставлен_для_проверки") and B >= 3 and r["confidence"] == "высокая":'),
    ("М109 матрица: нарушение по типовым значениям профиля", "pto_core/matrix.py",
     ' and B >= 3 and r["confidence"] == "высокая":', ' and B >= 3:'),
    ("М110 матрица: отсутствие подтверждает не инженер", "pto_core/matrix.py",
     'require(store, actor, ("engineer",), "подтверждение отсутствия документа")',
     'require(store, actor, ("engineer", "agent"), "подтверждение отсутствия документа")'),
    ("М111 матрица: отсутствие без источника подтверждения", "pto_core/matrix.py",
     'if not (p.get("ref") or "").strip() or not (p.get("reason") or "").strip():',
     'if not (p.get("reason") or "").strip():'),
    ("М112 матрица: документы без вида не учитываются", "pto_core/matrix.py", 'if ctx.unclassified:', 'if False:'),
    ("М113 матрица: текущий ремонт → «не требуется» без договора", "pto_core/matrix.py",
     'if all(rc.get("if_false") == "выяснить_договор" for _, rc in failed) and not contract:', 'if False:'),
    ("М114 матрица: спорные значения не переводят в «выяснить»", "pto_core/matrix.py",
     '    if out["disputes"]:\n        out["requirement"] = "требуется_выяснить"',
     '    if False:\n        out["requirement"] = "требуется_выяснить"'),
    ("М115 матрица: неутверждённый перечень ИД как основание", "pto_core/matrix.py",
     'elif s["kind"] == "перечень_ИД" and not (s["approved_by"] and s["approved_date"]):', 'elif False:'),
    ("М116 матрица: «требуется» при основании B2", "pto_core/matrix.py", '        elif B >= 3:', '        elif B >= 2:'),
    ("М117 форма: формат модели по расширению", "pto_core/matrix.py", 'if kinds == {want}:', 'if exts:'),
    ("М118 форма: модель требуется до 01.03.2026", "pto_core/matrix.py",
     'if {"в)": "в) ifc", "г)": "г) landxml"}[item] not in text.lower():', 'if False:'),
    ("М119 отпечаток: поле матрицы во всех наблюдениях", "pto_core/gates.py",
     'extra = {"mx": p["mx"]} if p.get("mx") else {}', 'extra = {"mx": p.get("mx")}'),
    ("М120 матрица: утверждение изменённого профиля", "pto_core/matrix.py",
     '    if d["fp"] != prow["sha"]:', '    if False:'),
    ("М121 матрица: строка объекта без подтверждённых работ", "pto_core/matrix.py",
     'exists_ok = any(_source_established(ctx.store, w)[0]', 'exists_ok = True or any(_source_established(ctx.store, w)[0]'),
    ("М122 OCR: знаки препинания считаются словами", "tools/ocr_compare.py",
     '    return any(c.isalnum() for c in nt(t))', '    return bool(nt(t))'),
    ('М123 матрица M01: вид документа не сверяется с правилом', 'pto_core/matrix.py',
     'return ("совместим" if dt.casefold() in {x.casefold() for x in _accepted(rule)} else "несовместим"), dt', 'return "совместим", dt'),
    ('М124 матрица M01: несовместимый вид не отклоняется при вычислении наличия', 'pto_core/matrix.py',
     'fit, dt = doc_kind_fit(ctx.store, p["lineage_key"], rule)', 'fit, dt = "совместим", ""'),
    ('М125 матрица M01: сводный PDF / вид не установлен засчитывается', 'pto_core/matrix.py',
     '        return "не_установлен", dt', '        return "совместим", dt'),
    ('М126 матрица M02: предположительная связь закрывает строку', 'pto_core/matrix.py',
     '        elif p["link_basis"] in ("инженер", "реестр_ИД") and role_of(ctx.store, p["actor"]) == "engineer":', '        elif True:'),
    ('М127 матрица M02: вопрос по неподтверждённой связи подавлен', 'pto_core/matrix.py',
     '                                                         "предоставлен_связь_не_подтверждена"):', '                                                         ):'),
    ('М128 матрица M02b: предположение не создаёт противоречия с отсутствием', 'pto_core/matrix.py',
     '        later = [p["lineage_key"] for p in firm] + [p["lineage_key"] for p in tentative]', '        later = []'),
    ('М129 матрица M02b: предположение скрывает подтверждённое отсутствие', 'pto_core/matrix.py',
     '    if last_absent:\n        base = {', '    if last_absent and not tentative:\n        base = {'),
    ('М130 матрица M02b: противоречие наличия даёт нарушение', 'pto_core/matrix.py',
     '        return "ВОПРОС", [r["presence"]["reason"] + " — замечание о нарушении не выдаётся до разрешения противоречия"]', '        return "НАРУШЕНИЕ", [r["presence"]["reason"]]'),
    ('М131 матрица M02b: ранняя связь инженера перекрывает позднее отсутствие', 'pto_core/matrix.py',
     '    if firm and (not last_absent or firm[-1]["id"] > last_absent["id"]):', '    if firm:'),
    ('М132 матрица M03: факт о другом предмете', 'pto_core/matrix.py',
     '    if subj.get("key") != tgt and not (tgt == OBJECT and subj.get("kind") == "объект"):', '    if False:'),
    ('М133 матрица M03: факт о другой характеристике', 'pto_core/matrix.py',
     '        if f["attribute"] != row["attr"]:', '        if False:'),
    ('М134 матрица M03: факт с другим значением', 'pto_core/matrix.py',
     '        if _norm_val(row["value"]) not in (_norm_val(f["value_raw"]), _norm_val(f["value_norm"])):', '        if False:'),
    ('М135 матрица M03: факт из другого документа', 'pto_core/matrix.py',
     '    if not d or not dv or dv["document_id"] != d["id"]:', '    if not d:'),
    ('М136 матрица M03: факт прежней версии документа', 'pto_core/matrix.py',
     '    if f["docversion_id"] != d["current_dv"]:', '    if False:'),
    ('М137 матрица M03: соответствие факта не проверяется', 'pto_core/matrix.py',
     '        bad = _fact_fits(store, row, f)', '        bad = None'),
    ('М138 OCR: путь Windows разбирается как POSIX (Linux)', 'tools/ocr_compare.py',
     '    return PureWindowsPath(str(path)).stem', '    return __import__("pathlib").PurePosixPath(str(path)).stem'),
    ('М139 матрица R01: отрицательный пункт перечня снимает доказанное требование нормы', 'pto_core/matrix.py',
     '        if norm_req:', '        if False:'),
    ('М140 матрица R01: конфликт без проверки выполнения условий нормы', 'pto_core/matrix.py',
     '    norm_req = bool(states and all(x == "выполнено" for x in states)', '    norm_req = True or bool(states and all(x == "выполнено" for x in states)'),
    ('М141 матрица R02: «не требуется» по типовым значениям закрывает замечание', 'pto_core/matrix.py',
     '        if r["confidence"] == "высокая" and not r["disputes"]:', '        if True:'),
    ('М142 матрица R02: неопределённая требуемость закрывает замечание', 'pto_core/matrix.py',
     'return "НЕ_ДОКАЗАНО", ("требуемость стала неопределённой: "', 'return "УСТРАНЕНО", ("требуемость стала неопределённой: "'),
    ('М143 матрица R02: исчезнувшая строка закрывает замечание', 'pto_core/matrix.py',
     'return "НЕ_ДОКАЗАНО", (f"строка {anchor[\'field\']} больше не строится', 'return "УСТРАНЕНО", (f"строка {anchor[\'field\']} больше не строится'),
    ('М144 матрица R02: правило удалено из профиля — замечание закрыто', 'pto_core/matrix.py',
     'return "НЕ_ДОКАЗАНО", f"строка {anchor[\'field\']} не вычисляется', 'return "УСТРАНЕНО", f"строка {anchor[\'field\']} не вычисляется'),
    ('М145 матрица R02: законное исключение требования не закрывает замечание', 'pto_core/matrix.py',
     'return "УСТРАНЕНО", f"документ не требуется:', 'return "НЕ_ДОКАЗАНО", f"документ не требуется:'),
    ('М146 матрица R03: «не требуется» без основания исключения', 'pto_core/matrix.py',
     '    if d.get("basis_type") not in BASIS_TYPES:', '    if d["decision"] == "требуется" and d.get("basis_type") not in BASIS_TYPES:'),
    ('М147 матрица R03: исключение по проекту/договору без документа описи', 'pto_core/matrix.py',
     '        if d["basis_type"] in DOC_BASES and not doc:', '        if False:'),
    ('М148 матрица R03: решению без ссылки автоматически присваивается B3', 'pto_core/matrix.py',
     '        return None, "документ основания не указан"', '        return 3, "документ основания не указан"'),
    ('М149 матрица R03: решение отменяет требование, установленное документами', 'pto_core/matrix.py',
     '        if dec["decision"] == "не_требуется" and norm_req and not defaults_used and not override:', '        if False:'),
    ('М150 матрица R03: ссылка на проект перекрывает норму', 'pto_core/matrix.py',
     'override = dB is not None and dB >= 3 and dec["basis_type"] in NORM_BASES', 'override = dB is not None and dB >= 3'),
    ('М151 матрица R03: высокая уверенность без проверенного основания', 'pto_core/matrix.py',
     'out["confidence"] = "высокая" if dB is not None and dB >= 3 else "средняя"', 'out["confidence"] = "высокая"'),
    ('М152 матрица R03: документ основания не проверяется по описи', 'pto_core/matrix.py',
     '    if doc and not _doc_exists(store, doc):', '    if False:'),
    ('М153 матрица R03: пункт нормы основания не проверяется по реестру', 'pto_core/matrix.py',
     '    if clause:\n        _clause_of(store, clause)', '    if False:\n        _clause_of(store, clause)'),
    ('М154 матрица R04: цитата исключения не ищется в тексте документа', 'pto_core/matrix.py',
     '        if not any(q in _norm_q(b["text_raw"]) for b in blocks):', '        if False:'),
    ('М155 матрица R04: цитата исключения не ищется в тексте пункта нормы', 'pto_core/matrix.py',
     '        if q not in _norm_q(v["text"]):', '        if False:'),
    ('М156 матрица R04: формулировка исключения не проверяется', 'pto_core/matrix.py',
     '    if not EXC_WORDING.search(q):', '    if False:'),
    ('М157 матрица R04: относимость исключения к строке не проверяется', 'pto_core/matrix.py',
     '    if db["applies_to"] not in {tkey, wt}:', '    if False:'),
    ('М158 матрица R04: условие исключения не проверяется', 'pto_core/matrix.py',
     '        if got is None or got != val or typ:', '        if False:'),
    ('М159 матрица R04: условие исключения по типовому значению профиля', 'pto_core/matrix.py',
     '        if got is None or got != val or typ:', '        if got is None or got != val:'),
    ('М160 матрица R04: положение прежней версии документа', 'pto_core/matrix.py',
     '"SELECT text_raw FROM text_block WHERE docversion_id=? AND page=? AND F>=2",', '"SELECT text_raw FROM text_block WHERE (docversion_id=? OR 1) AND page=? AND F>=2",'),
    ('М161 матрица R04: неподтверждённое исключение принимается', 'pto_core/matrix.py',
     '        if dec["decision"] == "не_требуется" and not exok:', '        if False:'),
    ('М162 матрица R04: решение без цитаты считается исключением', 'pto_core/matrix.py',
     '    if len(db["quote"]) < 10:', '    if False:'),
    ('М163 фиксация F01: SHA-256 эталона в рецензии не сверяется', 'tools/etalon_freeze.py',
     '    if (r.get("эталон") or {}).get("sha256") != esha:', '    if False:'),
    ('М164 фиксация F01: SHA-256 источников не сверяются', 'tools/etalon_freeze.py',
     '        if s.get("sha256") and have.get(s["id"]) != s["sha256"]:', '        if False:'),
    ('М165 фиксация F01: SHA-256 части А не сверяется', 'tools/etalon_freeze.py',
     '            if pa.get("sha256") != a_sha:', '            if False:'),
    ('М166 фиксация F01: заполненность части А не проверяется', 'tools/etalon_freeze.py',
     '                if a.get("format") != "pto-etalon-review-A/1" or not docs or not (a.get("рецензент") or "").strip():', '                if False:'),
    ('М167 фиксация F01: непроверенные позиции допускаются', 'tools/etalon_freeze.py',
     '    if open_:', '    if False:'),
    ('М168 фиксация F01: пропущенные позиции допускаются', 'tools/etalon_freeze.py',
     '    if missing:', '    if False:'),
    ('М169 фиксация F01: ошибка эталона не блокирует фиксацию', 'tools/etalon_freeze.py',
     '        elif d["разбор"] == "ошибка_эталона":', '        elif False:'),
    ('М170 фиксация F01: независимость рецензента не проверяется', 'tools/etalon_freeze.py',
     '    if not rv.get("не_разработчик_эталона") or any(x in name.casefold() for x in DEVELOPER):', '    if False:'),
    ('М171 фиксация F01: утверждение инженера не требуется', 'tools/etalon_freeze.py',
     '    if ai.get("решение") != "утверждено" or not (ai.get("имя") or "").strip() or not (ai.get("дата") or "").strip():', '    if False:'),
    ('М172 фиксация F01: ошибки рецензии не блокируют запись', 'tools/etalon_freeze.py',
     '    if errs:\n        print(json.dumps({**info, "записано": False', '    if False:\n        print(json.dumps({**info, "записано": False'),
    ('М173 фиксация F01: рецензент и утверждающий — одно лицо', 'tools/etalon_freeze.py',
     '    if name and name.casefold() == (ai.get("имя") or "").strip().casefold():', '    if False:'),
    ('М174 пилот: прогон без зафиксированного эталона', 'tools/pilot_p024.py',
     '    if not frozen.is_file() or not man.is_file():', '    if False:'),
    ('М175 пилот: изменённые исходные файлы не обнаруживаются', 'tools/pilot_p024.py',
     '        if f in want and sha(pilot / f) != want[f]:', '        if False:'),
    ('М176 пилот: связь, засчитанная без подтверждения, считается верной', 'tools/pilot_p024.py',
     '        elif st == "предоставлен":', '        elif False:'),
]


MODULES = ['test_p01','test_audit_regressions','test_p01_fix','test_p01_fix_independent2','test_p01_fix2','test_independent_fix3','test_p01_fix3','test_independent_fix4','test_p01_final','test_p02_1','test_p02_2_f2','test_p02_2_norms','test_p02_2_fix','test_independent_p022','test_p02_2n_base','test_p02_3_matrix','test_p02_3_ocr','test_p02_3_independent','test_new_edges_audit','test_p023b_independent_additional','test_independent_p023c_new','test_p023d_freeze_review','test_p02_4_freeze','test_p02_4_pilot', 'test_p02_4_mutation_gaps']


def prepare(tmp):
    """Копия проекта для мутации: код, тесты, профили, инструменты, эталон и эталонные результаты, на которые
    ссылаются тесты (test_results/p0.1/demo/export_итог). P0.2.4: до этого исправления три теста падали в любой копии,
    а мутация считалась пойманной по любому падению — прежние итоги «поймано» недостоверны."""
    for d in ("pto_core", "tests", "profiles", "tools", "etalon"):
        shutil.copytree(ROOT / d, tmp / d, ignore=shutil.ignore_patterns("__pycache__"))
    rel = Path("test_results") / "p0.1" / "demo" / "export_итог"
    shutil.copytree(ROOT / rel, tmp / rel)
    shutil.copy(ROOT / "pto-core.py", tmp / "pto-core.py")


def run_suite(root):
    code = ("import sys,unittest; sys.path.insert(0,'.'); "
            "r=unittest.TextTestRunner(verbosity=0).run(unittest.defaultTestLoader.loadTestsFromNames(" + repr(MODULES) + ")); "
            "[print('FAILED_ID', t.id()) for t, _ in r.failures + r.errors]; "
            "print('RESULT', r.testsRun, len(r.failures)+len(r.errors))")
    p = subprocess.run([sys.executable, "-I", "-B", "-c", code], cwd=str(root / "tests"), capture_output=True,
                       encoding="utf-8", errors="replace", timeout=1800)
    line = [ln for ln in p.stdout.splitlines() if ln.startswith("RESULT")]
    n, bad = map(int, line[-1].split()[1:]) if line else (0, -1)
    failed = sorted({ln.split(None, 1)[1].strip() for ln in p.stdout.splitlines() if ln.startswith("FAILED_ID")})
    if not line:
        failed = ["<набор не завершился>: " + p.stderr[-300:]]
    return n, bad, failed


def one(m, baseline):
    name, rel, old, new = m
    tmp = Path(tempfile.mkdtemp(prefix="pto14_mut_"))
    try:
        prepare(tmp)
        f = tmp / rel
        src = f.read_text(encoding="utf-8")
        if old not in src:
            return {"мутация": name, "применена": False, "поймана": None}
        f.write_text(src.replace(old, new, 1), encoding="utf-8")
        n, bad, failed = run_suite(tmp)
        extra = sorted(set(failed) - set(baseline))
        return {"мутация": name, "применена": True, "тестов": n, "упало": bad, "поймана": bool(extra),
                "поймали_тесты": extra}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--from-no", type=int, default=0, help="только мутации с номером не меньше (М123 → 123)")
    ap.add_argument("--only", type=int, nargs="*", default=[], help="только перечисленные номера мутаций")
    ap.add_argument("--jobs", type=int, default=1, help="параллельных прогонов (каждый — в своей копии)")
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="pto14_mut_base_"))
    try:
        prepare(tmp)
        bn, bbad, baseline = run_suite(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("БАЗА", bn, "тестов, упало", bbad, flush=True)
    if bbad != 0 or bn == 0:
        Path(a.out).write_text(json.dumps({"база": {"тестов": bn, "упало": bbad, "упавшие": baseline},
                                           "итог": "база не чистая — мутации не запускались"},
                                          ensure_ascii=False, indent=1), encoding="utf-8")
        print("база не чистая:", baseline, file=sys.stderr)
        return 2
    todo = [m for m in MUTATIONS if int(m[0].split()[0][1:]) >= a.from_no
            and (not a.only or int(m[0].split()[0][1:]) in a.only)]
    from concurrent.futures import ThreadPoolExecutor
    results = []
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
        for r in ex.map(lambda m: one(m, baseline), todo):
            results.append(r)
            print(r["мутация"], "не применена" if not r["применена"] else ("ПОЙМАНА" if r["поймана"] else "НЕ ПОЙМАНА"),
                  len(r.get("поймали_тесты", [])), flush=True)
    summary = {"база": {"тестов": bn, "упало": bbad}, "мутаций": len(results),
               "применено": sum(1 for r in results if r["применена"]),
               "поймано": sum(1 for r in results if r["поймана"]),
               "не_поймано": [r["мутация"] for r in results if r["применена"] and not r["поймана"]],
               "не_применено": [r["мутация"] for r in results if not r["применена"]], "результаты": results}
    Path(a.out).write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "результаты"}, ensure_ascii=False))
    return 0 if not summary["не_поймано"] and not summary["не_применено"] else 1


if __name__ == "__main__":
    sys.exit(main())
