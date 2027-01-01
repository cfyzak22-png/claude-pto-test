"""P0.2.3: матрица комплектности ИД — требуемость обосновывается, а не выводится из названия работы.

Проверяется: правило «название работы → обязательный акт» невозможно (ни в профиле, ни через значения по названию);
требуемость различает «требуется / не требуется / требуется выяснить», наличие — «предоставлен / не предоставлен для
проверки / подтверждено отсутствие / не установлено»; замечание «отсутствует» — НАРУШЕНИЕ только при требуемости B3
и подтверждённом отсутствии; режим текущего ремонта, противоречия источников, утверждённый перечень ИД, договор;
электронные форматы п. 5 порядка 344/пр по редакции на дату (модель и IFC/LandXML по дате не требуются); стабильность
ID замечаний при повторной загрузке профиля. Нормативная база — настоящая (profiles/basis, P0.2.2n). Данные объекта
синтетические."""
import copy, json, sys, unittest
import helpers as H
from pto_core import matrix as MX, findings as FI
from pto_core.util import PtoError

sys.path.insert(0, str(H.ROOT / "tools"))
import load_norm_base as LB  # noqa: E402

PROFILE = json.loads((H.ROOT / "profiles" / "requirements" / "eom_kl_out_1kv.json").read_text(encoding="utf-8"))
ENG = H.ENGINEER

FILES = {
    "01_ИД/АОСР-1_траншея.pdf": b"%PDF-1.4 synthetic AOSR-1",
    "01_ИД/АОСР-2_прокладка.pdf": b"%PDF-1.4 synthetic AOSR-2",
    "01_ИД/ЦИМ_трасса.ifc": b"ISO-10303-21;\nHEADER;\nFILE_SCHEMA(('IFC4'));\nENDSEC;\n",
    "01_ИД/ЦММ_трасса.xml": b"<?xml version=\"1.0\"?><LandXML version=\"1.2\"></LandXML>",
    "01_ИД/ЦММ_не_landxml.xml": b"<?xml version=\"1.0\"?><root/>",
    "01_ИД/ЦИМ_не_ifc.ifc": b"synthetic text named ifc",
    "01_ИД/ЦИМ_трасса_2.pdf": b"%PDF-1.4 synthetic model as pdf",
    "02_РД/РД_ЭС_синт.pdf": b"%PDF-1.4 synthetic RD",
    "03_Договор/Договор_синт.pdf": b"%PDF-1.4 synthetic contract",
    "03_Договор/Перечень_ИД_синт.pdf": b"%PDF-1.4 synthetic ID list",
    "04_Письма/Письмо_подрядчика_синт.pdf": b"%PDF-1.4 synthetic letter",
}
DOCS = [("АОСР-1", "АОСР", "ИД", "01_ИД/АОСР-1_траншея.pdf"), ("АОСР-2", "АОСР", "ИД", "01_ИД/АОСР-2_прокладка.pdf"),
        ("ЦИМ-1", "ЦИМ", "ИД", "01_ИД/ЦИМ_трасса.ifc"), ("ЦИМ-2", "ЦИМ", "ИД", "01_ИД/ЦИМ_трасса_2.pdf"),
        ("ЦММ-1", "ЦММ", "ИД", "01_ИД/ЦММ_трасса.xml"), ("ЦММ-2", "ЦММ", "ИД", "01_ИД/ЦММ_не_landxml.xml"),
        ("ЦИМ-3", "ЦИМ", "ИД", "01_ИД/ЦИМ_не_ifc.ifc"),
        ("РД-ЭС", "РД", "РД", "02_РД/РД_ЭС_синт.pdf"), ("ДОГОВОР-1", "договор", "иное", "03_Договор/Договор_синт.pdf"),
        ("ПЕРЕЧЕНЬ-ИД", "перечень_ИД", "иное", "03_Договор/Перечень_ИД_синт.pdf"),
        ("ПИСЬМО-7", "письмо", "иное", "04_Письма/Письмо_подрядчика_синт.pdf")]

WORKS = [("W-ТР", "Разработка траншеи для КЛ-0,4 кВ"), ("W-ПОСТ", "Устройство постели из песка"),
         ("W-КЛ", "Прокладка кабеля АВБбШв 4х120 в траншее"), ("W-ОТКР", "Прокладка кабеля по конструкциям ТП"),
         ("W-ЛЕНТА", "Укладка сигнальной ленты"), ("W-ЗАС", "Обратная засыпка траншеи"),
         ("W-КОНЦ", "Монтаж концевых муфт")]
MATERIALS = [("M-КАБ", "Кабель АВБбШв 4х120"), ("M-ПЕС", "Песок для постели")]


class Base(unittest.TestCase):
    def setUp(self):
        self.c = H.Case(FILES)
        self.s = self.c.s
        self.c.intake()
        m = {"documents": [{"lineage_key": l, "doc_type": t, "layer": ly, "number_raw": l,
                            "versions": [{"file": f, "page_from": 1, "page_to": 1, "content_fp": f"fp:{l}"}]}
                           for l, t, ly, f in DOCS]}
        self.c.load(m, adapt=False)
        LB.load(self.s, ENG)

    def tearDown(self):
        self.c.close()

    def tx(self, fn, *a, actor=ENG):
        with self.s.tx("mx.test", actor):
            return fn(self.s, *a, actor)

    def profile(self, prof=None):
        return self.tx(MX.load_profile, copy.deepcopy(prof or PROFILE))

    def obj(self, regime="строительство", oks="да", dates="10.04.2026–30.06.2026", extra=None, src="ДОГОВОР-1",
            actor=ENG, works=WORKS, materials=MATERIALS, wsrc=("РД", "РД-ЭС")):
        attrs = [{"target": MX.OBJECT, "attr": "режим", "value": regime, "source_kind": "договор", "source_ref": src},
                 {"target": MX.OBJECT, "attr": "объект_капитального_строительства", "value": oks,
                  "source_kind": "РД", "source_ref": "РД-ЭС"},
                 {"target": MX.OBJECT, "attr": "дата_работ", "value": dates, "source_kind": "РД", "source_ref": "РД-ЭС"}]
        attrs = [a for a in attrs if a["value"]]
        tg = [{"key": k, "name": n, "source_kind": wsrc[0], "source_ref": wsrc[1]} for k, n in works] + \
             [{"key": k, "name": n, "kind": "материал", "source_kind": wsrc[0], "source_ref": wsrc[1]} for k, n in materials]
        return self.tx(MX.load, {"targets": tg, "attrs": attrs + list(extra or [])}, actor=actor)

    def approve(self):
        return self.tx(MX.approve_profile, {"reason": "проект профиля проверен для объекта (синт.)"})

    def m(self):
        return {r["row"]: r for r in MX.build(self.s)["строки"]}

    def run_issues(self):
        rid, props = MX.run(self.s)
        FI.process(self.s, rid, props, {"rules": [MX.RULE], "lineages": []})
        return {json.loads(i["anchor_json"])["field"]: i for i in self.s.q("SELECT * FROM issue WHERE rule=?", (MX.RULE,))}

    def ready(self, **kw):
        self.profile()
        self.obj(**kw)
        self.approve()
        return self.m()


class X1_NoNameToMandatory(Base):
    def test_rule_without_conditions_rejected(self):
        p = copy.deepcopy(PROFILE)
        p["rules"][0]["conditions"] = []
        with self.assertRaisesRegex(PtoError, "названию"):
            self.profile(p)
        p = copy.deepcopy(PROFILE)
        p["rules"][0]["conditions"].append({"attr": "название", "op": "eq", "value": "траншея"})
        with self.assertRaisesRegex(PtoError, "названию"):
            self.profile(p)

    def test_composition_clause_alone_never_requires(self):
        """П. 3 состава (B2, B3 после утверждения) не делает АОСР обязательным без условий скрываемости."""
        self.profile()
        self.obj()
        self.approve()
        rows = self.m()
        self.assertEqual(rows["АОСР|W-ОТКР"]["requirement"], "не_требуется", "открытая прокладка не скрывается")
        self.assertEqual(rows["АОСР|W-КОНЦ"]["requirement"], "не_требуется")
        self.assertEqual(rows["АОСР|W-ЗАС"]["requirement"], "требуется_выяснить", "скрываемость засыпки — по РД")
        self.assertIn("скрывается ли результат", " ".join(rows["АОСР|W-ЗАС"]["questions"]).lower())

    def test_names_only_give_no_requirement_and_no_findings(self):
        """Работы известны только из названия договора («текущий ремонт…») — ничего не требуется, замечаний нет."""
        self.profile()
        self.obj(wsrc=("название", "договор: «Текущий ремонт КЛ-0,4 кВ»"),
                 extra=[], regime="строительство")
        self.approve()
        rows = self.m()
        self.assertTrue(rows)
        self.assertFalse([r["row"] for r in rows.values() if r["requirement"] == "требуется"])
        self.assertFalse(self.run_issues())

    def test_regime_from_title_is_not_established(self):
        self.profile()
        attrs = [{"target": MX.OBJECT, "attr": "режим", "value": "текущий_ремонт", "source_kind": "название",
                  "source_ref": "Договор «Текущий ремонт»"}]
        self.tx(MX.load, {"targets": [{"key": "W-КЛ", "name": "Прокладка кабеля в траншее", "source_kind": "РД",
                                       "source_ref": "РД-ЭС"}], "attrs": attrs})
        self.approve()
        r = self.m()["АОСР|W-КЛ"]
        self.assertEqual(r["requirement"], "требуется_выяснить")
        self.assertEqual(r["conditions"][0]["state"], "не_установлено")

    def test_unapproved_profile_defaults_not_established(self):
        self.profile()
        self.obj()
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual(r["requirement"], "требуется_выяснить")
        self.assertIn("не утвержд", " ".join(r["reasons"]))

    def test_profile_change_invalidates_approval(self):
        rows = self.ready()
        self.assertEqual(rows["АОСР|W-ТР"]["requirement"], "требуется")
        p = copy.deepcopy(PROFILE)
        p["version"] = PROFILE["version"] + "-изм"   # любое изменение профиля (версия профиля сама стала 0.2)
        self.profile(p)
        self.assertEqual(self.m()["АОСР|W-ТР"]["requirement"], "требуется_выяснить")


class X2_Requirement(Base):
    def test_hidden_works_required_with_basis(self):
        rows = self.ready()
        for k in ("АОСР|W-ТР", "АОСР|W-ПОСТ", "АОСР|W-КЛ", "АОСР|W-ЛЕНТА"):
            r = rows[k]
            self.assertEqual(r["requirement"], "требуется", k)
            self.assertEqual(r["basis"]["B"], 3)
            self.assertIn("344/пр состав п. 3", r["basis"]["ref"])
            self.assertEqual(r["confidence"], "средняя", "по типовым значениям профиля")
            self.assertTrue(all(c["state"] == "выполнено" for c in r["conditions"]))
        self.assertEqual(rows["ИГС|ОБЪЕКТ"]["requirement"], "требуется")
        self.assertEqual(rows["ОЖР|ОБЪЕКТ"]["requirement"], "требуется")
        self.assertEqual(rows["ДК|M-КАБ"]["requirement"], "требуется")
        self.assertEqual(rows["ПРОТ_ИЗОЛЯЦИЯ|ОБЪЕКТ"]["requirement"], "требуется")
        # протокол и схема — по линии/участку, а не по каждой работе прокладки
        self.assertEqual([k for k in rows if k.startswith(("ПРОТ_ИЗОЛЯЦИЯ|", "ИГС|"))], ["ИГС|ОБЪЕКТ", "ПРОТ_ИЗОЛЯЦИЯ|ОБЪЕКТ"])

    def test_explicit_only_documents_not_invented(self):
        rows = self.ready()
        for k in ("АОУС|W-КЛ", "СПЕЦЖ|ОБЪЕКТ"):
            self.assertEqual(rows[k]["requirement"], "требуется_выяснить", k)
        self.assertEqual(rows["ИС_отступления|ОБЪЕКТ"]["requirement"], "требуется_выяснить")
        self.assertNotIn("АООК|W-КЛ", rows, "ответственные конструкции — только для конструкций")

    def test_explicit_fact_overrides_default(self):
        rows = self.ready(extra=[{"target": "W-ЗАС", "attr": "скрываемость", "value": "да", "source_kind": "РД",
                                  "source_ref": "РД-ЭС"},
                                 {"target": "W-ЗАС", "attr": "контроль_после_закрытия", "value": "невозможен",
                                  "source_kind": "РД", "source_ref": "РД-ЭС"},
                                 {"target": MX.OBJECT, "attr": "отступления_от_ПД", "value": "нет",
                                  "source_kind": "инженер", "source_ref": ""}])
        self.assertEqual((rows["АОСР|W-ЗАС"]["requirement"], rows["АОСР|W-ЗАС"]["confidence"]), ("требуется", "высокая"))
        self.assertEqual(rows["ИС_отступления|ОБЪЕКТ"]["requirement"], "не_требуется")

    def test_conflicting_sources_and_unconfirmed_claims_go_to_dispute(self):
        self.profile()
        self.obj(extra=[{"target": "W-ТР", "attr": "скрываемость", "value": "нет", "source_kind": "РД", "source_ref": "РД-ЭС"},
                        {"target": "W-ТР", "attr": "скрываемость", "value": "да", "source_kind": "инженер"}])
        self.tx(MX.set_attr, {"target": "W-ПОСТ", "attr": "скрываемость", "value": "нет", "source_kind": "РД",
                              "source_ref": "РД-ЭС"}, actor="агент")
        self.approve()
        rows = self.m()
        for k in ("АОСР|W-ТР", "АОСР|W-ПОСТ"):
            self.assertEqual(rows[k]["requirement"], "требуется_выяснить", k)
            self.assertTrue(rows[k]["disputes"], k)

    def test_value_from_document_outside_inventory_not_established(self):
        rows = self.ready(extra=[{"target": "W-ЗАС", "attr": "скрываемость", "value": "да", "source_kind": "РД",
                                  "source_ref": "РД-НЕТ-В-ОПИСИ"}])
        self.assertEqual(rows["АОСР|W-ЗАС"]["requirement"], "требуется_выяснить")

    def test_conditions_met_but_basis_below_B3(self):
        """Вид работы по коду, условия — из РД, но профиль не утверждён: пункт состава B2 — только «выяснить»."""
        self.profile()
        self.obj(works=[])
        self.tx(MX.load, {"targets": [{"key": "W-К", "name": "Засыпка", "work_type": "засыпка", "type_basis": "код",
                                       "source_kind": "РД", "source_ref": "РД-ЭС"}],
                          "attrs": [{"target": "W-К", "attr": a, "value": v, "source_kind": "РД", "source_ref": "РД-ЭС"}
                                    for a, v in (("скрываемость", "да"), ("контроль_после_закрытия", "невозможен"))]})
        r = self.m()["АОСР|W-К"]
        self.assertEqual(r["composition"]["B"], 2)
        self.assertEqual(r["requirement"], "требуется_выяснить")
        self.assertTrue(all(c["state"] == "выполнено" for c in r["conditions"]))

    def test_no_dates_no_B3(self):
        self.profile()
        self.obj(dates="")
        self.approve()
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual(r["requirement"], "требуется_выяснить")
        self.assertIn("B1", " ".join(r["reasons"]))

    def test_unestablished_work_existence(self):
        self.profile()
        self.obj(wsrc=("РД", "РД-ЭС"))
        self.tx(MX.add_target, {"key": "W-ДОП", "name": "Разработка траншеи на участке 2", "source_kind": "РД",
                                "source_ref": "РД-ЭС"}, actor="агент")
        self.approve()
        self.assertEqual(self.m()["АОСР|W-ДОП"]["requirement"], "требуется_выяснить")

    def test_ambiguous_work_type_is_dispute(self):
        self.profile()
        self.obj(works=WORKS + [("W-ДВА", "Устройство постели и укладка сигнальной ленты")])
        res = self.approve()
        self.assertTrue(any("W-ДВА" in d for d in res["спорные_не_утверждены"]))
        mx = MX.build(self.s)
        self.assertTrue(any(u["target"] == "W-ДВА" for u in mx["без_вида"]))
        self.assertFalse([r for r in mx["строки"] if r["target"] == "W-ДВА"])


class X3_RegimeAndSources(Base):
    def test_current_repair_without_contract_is_question(self):
        rows = self.ready(regime="текущий_ремонт")
        r = rows["АОСР|W-ТР"]
        self.assertEqual((r["requirement"], r["confidence"]), ("требуется_выяснить", "низкая"))
        self.assertIn("договор", " ".join(r["questions"]))
        self.assertFalse(self.run_issues())

    def contract(self, items, kind="договор", **kw):
        d = {"key": "SRC-" + kind, "kind": kind, "ref": f"{kind} синт. № 1", "lineage_key": "ДОГОВОР-1" if kind == "договор"
             else "ПЕРЕЧЕНЬ-ИД", "items": items}
        d.update(kw)
        return self.tx(MX.add_req_source, d)

    def test_current_repair_contract_decides(self):
        self.profile()
        self.obj(regime="текущий_ремонт")
        self.contract([{"doc_kind": "АОСР", "target": "W-КЛ", "required": True, "note": "п. 7.3 договора (синт.)"}])
        self.approve()
        rows = self.m()
        self.assertEqual(rows["АОСР|W-КЛ"]["requirement"], "требуется")
        self.assertEqual(rows["АОСР|W-КЛ"]["basis"]["type"], "договор")
        self.assertEqual(rows["АОСР|W-ТР"]["requirement"], "не_требуется", "договор загружен и не требует")
        self.assertEqual(rows["ОЖР|ОБЪЕКТ"]["requirement"], "не_требуется")

    def test_approved_id_list(self):
        self.profile()
        self.obj()
        self.contract([{"doc_kind": "АОУС", "work_type": "прокладка_траншея", "required": True},
                       {"doc_kind": "АОСР", "target": "W-ЛЕНТА", "required": False}],
                      kind="перечень_ИД", approved_by="заказчик (синт.)", approved_date="01.04.2026", complete=True)
        self.approve()
        rows = self.m()
        self.assertEqual((rows["АОУС|W-КЛ"]["requirement"], rows["АОУС|W-КЛ"]["basis"]["type"]), ("требуется", "перечень_ИД"))
        self.assertEqual(rows["АОУС|W-ОТКР"]["requirement"], "не_требуется", "нет в полном утверждённом перечне")
        # Исправлено по аудиту P0.2.3a (R01): раньше здесь ожидалось «не_требуется» с пометкой о противоречии, т. е.
        # отрицательный пункт перечня молча снимал доказанное требование нормы (лента скрывается, B3). Теперь —
        # конфликт источников: «требуется_выяснить» с обоими основаниями, решает инженер.
        self.assertEqual(rows["АОСР|W-ЛЕНТА"]["requirement"], "требуется_выяснить")
        self.assertEqual(rows["АОСР|W-ЛЕНТА"]["basis"]["path"], "конфликт источников")
        self.assertTrue(rows["АОСР|W-ЛЕНТА"]["disputes"], "противоречие профилю видно инженеру")
        self.assertEqual(rows["СПЕЦЖ|ОБЪЕКТ"]["requirement"], "не_требуется")

    def test_unapproved_list_is_not_basis(self):
        self.profile()
        self.obj()
        self.contract([{"doc_kind": "АОУС", "work_type": "прокладка_траншея", "required": True}], kind="перечень_ИД")
        self.approve()
        r = self.m()["АОУС|W-КЛ"]
        self.assertEqual(r["requirement"], "требуется_выяснить")
        self.assertIn("утверждение заказчиком не подтверждено", " ".join(r["reasons"]))

    def test_row_decision_needs_basis_and_engineer(self):
        self.ready()
        with self.assertRaisesRegex(PtoError, "basis_ref"):
            self.tx(MX.decide_row, {"row": "СПЕЦЖ|ОБЪЕКТ", "decision": "требуется", "basis_type": "проект",
                                    "reason": "р"})
        with self.assertRaisesRegex(PtoError, "не имеет права"):
            self.tx(MX.decide_row, {"row": "СПЕЦЖ|ОБЪЕКТ", "decision": "требуется", "basis_type": "проект",
                                    "basis_ref": "ППР", "reason": "р"}, actor="агент")
        self.tx(MX.decide_row, {"row": "СПЕЦЖ|ОБЪЕКТ", "decision": "требуется", "basis_type": "проект",
                                "basis_ref": "РД-ЭС, лист 1 (синт.)", "reason": "журнал прокладки предусмотрен РД"})
        self.assertEqual(self.m()["СПЕЦЖ|ОБЪЕКТ"]["requirement"], "требуется")


class X4_PresenceAndFindings(Base):
    def test_not_provided_is_question_not_violation(self):
        self.ready(extra=[{"target": "W-ТР", "attr": a, "value": v, "source_kind": "РД", "source_ref": "РД-ЭС"}
                          for a, v in (("скрываемость", "да"), ("контроль_после_закрытия", "невозможен"))])
        self.assertEqual(self.m()["АОСР|W-ТР"]["confidence"], "высокая")
        iss = self.run_issues()
        self.assertTrue(iss)
        self.assertEqual({i["klass"] for i in iss.values()}, {"ВОПРОС"})
        self.assertNotIn("АОСР|W-ОТКР", iss)
        self.assertNotIn("АОУС|W-КЛ", iss, "требуется_выяснить — замечания нет")

    def test_confirmed_absence_needs_engineer_and_source(self):
        self.ready(extra=[{"target": "W-ТР", "attr": a, "value": v, "source_kind": "РД", "source_ref": "РД-ЭС"}
                          for a, v in (("скрываемость", "да"), ("контроль_после_закрытия", "невозможен"))])
        with self.assertRaisesRegex(PtoError, "ref"):
            self.tx(MX.set_presence, {"row": "АОСР|W-ТР", "status": "подтверждено_отсутствие", "reason": "нет в комплекте"})
        with self.assertRaisesRegex(PtoError, "не имеет права"):
            self.tx(MX.set_presence, {"row": "АОСР|W-ТР", "status": "подтверждено_отсутствие", "ref": "ПИСЬМО-7",
                                      "reason": "р"}, actor="агент")
        for row in ("АОСР|W-ТР", "АОСР|W-ПОСТ"):
            self.tx(MX.set_presence, {"row": row, "status": "подтверждено_отсутствие", "ref": "ПИСЬМО-7",
                                      "reason": "подрядчик письмом сообщил, что акт не оформлялся (синт.)"})
        iss = self.run_issues()
        self.assertEqual(iss["АОСР|W-ТР"]["klass"], "НАРУШЕНИЕ", "скрываемость — по РД")
        self.assertEqual(iss["АОСР|W-ПОСТ"]["klass"], "ВОПРОС", "только типовые значения профиля — не нарушение")
        self.assertEqual(iss["АОСР|W-ЛЕНТА"]["klass"], "ВОПРОС", "не предоставлен — запрос")

    def test_presence_for_unknown_row_rejected(self):
        self.ready()
        with self.assertRaisesRegex(PtoError, "правило"):
            self.tx(MX.set_presence, {"row": "НЕТ_ПРАВИЛА|W-ТР", "status": "предоставлен", "lineage_key": "АОСР-1"})
        with self.assertRaisesRegex(PtoError, "не зарегистрированы"):
            self.tx(MX.set_presence, {"row": "АОСР|W-НЕТ", "status": "предоставлен", "lineage_key": "АОСР-1"})

    def test_confirmed_absence_of_unrequired_document_gives_no_finding(self):
        self.ready()
        self.tx(MX.set_presence, {"row": "АОСР|W-ОТКР", "status": "подтверждено_отсутствие", "ref": "ПИСЬМО-7",
                                  "reason": "не оформлялся"})
        self.assertNotIn("АОСР|W-ОТКР", self.run_issues())

    def test_link_by_name_is_not_presence_proof_and_keeps_question(self):
        """Исправлено по аудиту P0.2.3 (M02). Прежний тест требовал, чтобы связь по названию гасила замечание —
        это закрепляло пропуск: строка выглядела закрытой, хотя содержание документа и его связь с работой никто не
        проверял. Теперь остаётся ВОПРОС «подтвердить содержание и связь», документ отсутствующим не объявляется;
        подтверждение инженером закрывает вопрос с тем же ID."""
        self.ready()
        self.tx(MX.set_presence, {"row": "АОСР|W-ТР", "status": "предоставлен", "lineage_key": "АОСР-1",
                                  "link_basis": "инженер"}, actor="агент")
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual(r["presence"]["status"], "предоставлен_связь_не_подтверждена")
        self.assertTrue(any("Подтвердить содержание" in q for q in r["questions"]))
        iss = self.run_issues()["АОСР|W-ТР"]
        self.assertEqual(iss["klass"], "ВОПРОС")
        self.assertIn("связь не подтверждена", iss["title"])
        self.assertNotIn("отсутств", iss["title"])
        self.assertNotIn("не предоставлен", iss["title"])
        self.tx(MX.set_presence, {"row": "АОСР|W-ТР", "status": "предоставлен", "lineage_key": "АОСР-1",
                                  "link_basis": "инженер"})
        after = self.run_issues()["АОСР|W-ТР"]
        self.assertEqual((after["id"], after["status"]), (iss["id"], "не_воспроизводится"))

    def test_presence_resolves_and_ids_stable(self):
        self.ready()
        first = {k: v["id"] for k, v in self.run_issues().items()}
        # повторная загрузка того же профиля и повторное утверждение — ID не меняются
        self.profile()
        self.approve()
        again = {k: v["id"] for k, v in self.run_issues().items()}
        self.assertEqual(first, again)
        self.tx(MX.set_presence, {"row": "АОСР|W-КЛ", "status": "предоставлен", "lineage_key": "АОСР-2",
                                  "link_basis": "инженер"})
        after = self.run_issues()
        self.assertEqual(after["АОСР|W-КЛ"]["status"], "не_воспроизводится")
        self.assertEqual(after["АОСР|W-КЛ"]["id"], first["АОСР|W-КЛ"])
        self.assertEqual({k: v["id"] for k, v in after.items()}, first)

    def test_unclassified_documents_make_presence_unknown(self):
        self.c.load({"documents": [{"lineage_key": "СКАН-БЕЗ-ВИДА", "doc_type": "", "layer": "ИД", "number_raw": "",
                                    "versions": [{"file": "01_ИД/АОСР-1_траншея.pdf", "page_from": 2, "page_to": 2,
                                                  "content_fp": "fp:скан"}]}]}, adapt=False)
        self.ready()
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual(r["presence"]["status"], "не_установлено")
        self.assertNotIn("АОСР|W-ТР", self.run_issues())


class X7_AuditFixes(Base):
    """Исправления по независимому аудиту P0.2.3: M01 (вид документа), M02/M02b (предположительная связь,
    противоречие с подтверждённым отсутствием), M03 (посторонний факт F2)."""
    HIGH = [{"target": "W-ТР", "attr": a, "value": v, "source_kind": "РД", "source_ref": "РД-ЭС"}
            for a, v in (("скрываемость", "да"), ("контроль_после_закрытия", "невозможен"))]

    def retype(self, lin, dt):
        d = self.s.one("SELECT id FROM document WHERE lineage_key=?", (lin,))
        with self.s.tx("test.retype", ENG):
            self.s.update("document", d["id"], {"doc_type": dt})

    def link(self, row, lin, actor=ENG, basis="инженер"):
        self.tx(MX.set_presence, {"row": row, "status": "предоставлен", "lineage_key": lin, "link_basis": basis},
                actor=actor)

    def absent(self, row):
        self.tx(MX.set_presence, {"row": row, "status": "подтверждено_отсутствие", "ref": "ПИСЬМО-7",
                                  "reason": "подрядчик письмом сообщил, что акт не оформлялся (синт.)"})

    # M01
    def test_incompatible_type_refused_at_link(self):
        self.ready()
        with self.assertRaisesRegex(PtoError, "вид «РД».*связь отклонена"):
            self.link("АОСР|W-ТР", "РД-ЭС")
        with self.assertRaisesRegex(PtoError, "связь отклонена"):
            self.link("АОСР|W-ТР", "ДОГОВОР-1", actor="агент", basis="название")
        self.assertEqual(self.m()["АОСР|W-ТР"]["presence"]["status"], "не_предоставлен_для_проверки")

    def test_reclassified_document_stops_covering_row(self):
        self.ready()
        self.link("АОСР|W-ТР", "АОСР-1")
        self.assertEqual(self.m()["АОСР|W-ТР"]["presence"]["status"], "предоставлен")
        self.retype("АОСР-1", "РД")       # вид в описи исправлен: это лист РД, а не акт
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual(r["presence"]["status"], "не_предоставлен_для_проверки")
        self.assertTrue(any("отклонена" in q for q in r["questions"]))
        self.assertEqual(self.run_issues()["АОСР|W-ТР"]["klass"], "ВОПРОС")

    def test_equivalent_inventory_types_accepted(self):
        self.ready()
        self.retype("АОСР-2", "сертификат")
        self.link("ДК|M-КАБ", "АОСР-2")
        self.assertEqual(self.m()["ДК|M-КАБ"]["presence"]["status"], "предоставлен")
        with self.assertRaisesRegex(PtoError, "связь отклонена"):
            self.link("АОСР|W-КЛ", "АОСР-2")

    def test_container_or_untyped_document_needs_clarification(self):
        self.ready()
        self.retype("АОСР-2", "сводный")  # запись описи — сводный PDF, а не логический документ
        self.link("АОСР|W-КЛ", "АОСР-2")
        r = self.m()["АОСР|W-КЛ"]
        self.assertEqual(r["presence"]["status"], "предоставлен_связь_не_подтверждена")
        self.assertTrue(any("Уточнить вид документа «АОСР-2»" in q and "логический" in q for q in r["questions"]))
        self.assertEqual(self.run_issues()["АОСР|W-КЛ"]["klass"], "ВОПРОС")

    def test_profile_doc_types_validated(self):
        p = copy.deepcopy(PROFILE)
        p["rules"][0]["doc_types"] = ["сводный"]
        with self.assertRaisesRegex(PtoError, "doc_types"):
            self.profile(p)

    # M02b
    def test_title_guess_does_not_hide_confirmed_absence(self):
        self.ready(extra=self.HIGH)
        self.absent("АОСР|W-ТР")
        first = self.run_issues()["АОСР|W-ТР"]
        self.assertEqual(first["klass"], "НАРУШЕНИЕ")
        self.link("АОСР|W-ТР", "АОСР-1", actor="агент", basis="название")
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual(r["presence"]["status"], "подтверждено_отсутствие")
        self.assertTrue(r["presence"]["conflict"])
        self.assertTrue(any("противоречие" in q for q in r["questions"]))
        again = self.run_issues()["АОСР|W-ТР"]
        self.assertEqual((again["id"], again["klass"]), (first["id"], "ВОПРОС"), "до разрешения — не нарушение")

    def test_later_engineer_link_resolves_earlier_absence(self):
        self.ready(extra=self.HIGH)
        self.absent("АОСР|W-ТР")
        first = self.run_issues()["АОСР|W-ТР"]
        self.link("АОСР|W-ТР", "АОСР-1")
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual(r["presence"]["status"], "предоставлен")
        self.assertIn("снято более поздней записью", r["presence"]["reason"])
        after = self.run_issues()["АОСР|W-ТР"]
        self.assertEqual((after["id"], after["status"]), (first["id"], "не_воспроизводится"))

    def test_absence_after_engineer_link_is_conflict(self):
        self.ready(extra=self.HIGH)
        self.link("АОСР|W-ТР", "АОСР-1")
        self.absent("АОСР|W-ТР")
        r = self.m()["АОСР|W-ТР"]
        self.assertTrue(r["presence"].get("conflict"))
        self.assertEqual(self.run_issues()["АОСР|W-ТР"]["klass"], "ВОПРОС")

    # M03
    def facts(self, *items):
        subj = sorted({x[1] for x in items})
        self.c.load({"subjects": [{"key": k, "kind": "работа", "name": k} for k in subj],
                     "text_blocks": [{"key": f"TB_{k}", "doc": "РД-ЭС", "page": 1, "zone": k, "field_path": f"п.{k}",
                                      "text_raw": v, "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]}
                                     for k, s, a, v in items],
                     "evidence": [{"key": f"EV_{k}", "doc": "РД-ЭС", "page": 1, "zone": k, "field_path": f"п.{k}",
                                   "quote_raw": v, "method": "текстовый_слой", "text_block": f"TB_{k}"}
                                  for k, s, a, v in items],
                     "facts": [{"key": k, "doc": "РД-ЭС", "subject": s, "attribute": a, "value_raw": v,
                                "evidence": [f"EV_{k}"], "field_path": f"п.{k}", "link_level": 2, "link_basis": "позиция"}
                               for k, s, a, v in items]})
        for k, *_ in items:
            self.assertEqual(self.s.one("SELECT F FROM fact WHERE key=?", (k,))["F"], 2, k)

    def attr(self, target, a, v, fact, ref="РД-ЭС"):
        self.tx(MX.set_attr, {"target": target, "attr": a, "value": v, "source_kind": "РД", "source_ref": ref,
                              "fact": fact}, actor="агент")

    def test_matching_F2_fact_confirms_condition(self):
        self.ready()
        self.facts(("F_СКР", "W-ЗАС", "скрываемость", "да"), ("F_КОН", "W-ЗАС", "контроль_после_закрытия", "невозможен"))
        self.attr("W-ЗАС", "скрываемость", "да", "F_СКР")
        self.attr("W-ЗАС", "контроль_после_закрытия", "невозможен", "F_КОН")
        r = self.m()["АОСР|W-ЗАС"]
        self.assertEqual((r["requirement"], r["confidence"]), ("требуется", "высокая"))

    def test_fact_must_match_subject_attribute_value_document_version(self):
        self.ready()
        self.facts(("F_СКР", "W-ЗАС", "скрываемость", "да"), ("F_ЧУЖ", "W-ТР", "скрываемость", "да"),
                   ("F_НЕТ", "W-ЗАС", "скрываемость", "нет"), ("F_МАР", "W-ЗАС", "марка", "ЛСЭ-400"))
        row = lambda f, a="скрываемость", v="да", ref="РД-ЭС": {  # noqa: E731
            "target": "W-ЗАС", "attr": a, "value": v, "source_kind": "РД", "source_ref": ref, "fact_key": f,
            "actor": "агент"}
        self.assertTrue(MX._source_established(self.s, row("F_СКР"))[0])
        for r, why in ((row("F_ЧУЖ"), "относится к «W-ТР»"), (row("F_МАР"), "о характеристике «марка»"),
                       (row("F_НЕТ"), "прочитано «нет»"), (row("F_СКР", ref="ДОГОВОР-1"), "другого документа")):
            ok, msg = MX._source_established(self.s, r)
            self.assertFalse(ok, why)
            self.assertIn(why, msg)
        d = self.s.one("SELECT id FROM document WHERE lineage_key='РД-ЭС'")
        with self.s.tx("test.newversion", ENG):
            self.s.update("document", d["id"], {"current_dv": "DV-НОВАЯ"})   # у РД появилась новая версия
        ok, msg = MX._source_established(self.s, row("F_СКР"))
        self.assertFalse(ok)
        self.assertIn("прежней версии", msg)


class X8_AuditFixes2(Base):
    """Исправления по аудиту P0.2.3a: R01 (отрицательный пункт перечня и доказанное требование нормы),
    R02 (повторная проверка не закрывает замечание при неопределённой требуемости)."""
    HIGH, link, absent = X7_AuditFixes.HIGH, X7_AuditFixes.link, X7_AuditFixes.absent

    def neg_list(self, target):
        self.tx(MX.add_req_source, {"key": "SRC-NEG", "kind": "перечень_ИД", "lineage_key": "ПЕРЕЧЕНЬ-ИД",
                                    "ref": "Перечень ИД (синт.)", "approved_by": "заказчик (синт.)",
                                    "approved_date": "01.04.2026", "complete": True,
                                    "items": [{"doc_kind": "АОСР", "target": target, "required": False}]})

    def decide(self, row, decision, **kw):
        d = {"row": row, "decision": decision, "basis_type": "проект", "basis_ref": "РД-ЭС, лист 7 (синт.)",
             "basis_doc": "РД-ЭС", "reason": "решение инженера по строке (синт.)"}
        d.update(kw)
        self.tx(MX.decide_row, d)

    def changed_profile(self, drop_type=None, drop_rule=None):
        p = copy.deepcopy(PROFILE)
        p["version"] += "-изм"
        if drop_rule:
            p["rules"] = [r for r in p["rules"] if r["key"] != drop_rule]
        if drop_type:
            for r in p["rules"]:
                if drop_type in r.get("work_types", []) and len(r["work_types"]) > 1:
                    r["work_types"].remove(drop_type)
        self.profile(p)

    # R01
    def test_negative_list_vs_proven_norm_is_conflict_with_both_bases(self):
        self.ready(extra=self.HIGH)
        self.assertEqual(self.m()["АОСР|W-ТР"]["requirement"], "требуется")
        self.neg_list("W-ТР")
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual(r["requirement"], "требуется_выяснить")
        self.assertEqual(r["basis"]["norm"]["B"], 3)
        self.assertEqual(r["basis"]["negative"]["type"], "перечень_ИД")
        self.assertTrue(any("Разрешить конфликт" in q for q in r["questions"]))

    def test_negative_list_decides_when_norm_not_established(self):
        """Законное исключение: скрываемость засыпки не установлена (норма не доказана) — перечень решает."""
        self.ready()
        self.assertEqual(self.m()["АОСР|W-ЗАС"]["requirement"], "требуется_выяснить")
        self.neg_list("W-ЗАС")
        r = self.m()["АОСР|W-ЗАС"]
        self.assertEqual((r["requirement"], r["basis"]["path"]), ("не_требуется", "явный источник"))
        self.assertFalse(r["disputes"])

    def test_engineer_resolves_conflict(self):
        """Изменено в P0.2.3c (R03) и P0.2.3d (R04): конфликт с требованием, условия которого установлены документами,
        не разрешают ни ссылка на проект, ни тот же пункт состава, ни пункт без формулировки исключения. В реестре
        344/пр пункта-исключения нет — положительный случай нормы здесь не моделируется."""
        self.ready(extra=self.HIGH)
        self.neg_list("W-ТР")
        self.decide("АОСР|W-ТР", "не_требуется")
        self.assertEqual(self.m()["АОСР|W-ТР"]["requirement"], "требуется_выяснить", "проект не отменяет норму")
        norm = {"basis_type": "норма_отсылка", "basis_doc": "", "basis_applies_to": "W-ТР", "basis_condition": "безусловно"}
        self.decide("АОСР|W-ТР", "не_требуется", basis_clause="344/пр|состав|3", basis_ref="344/пр состав п. 3",
                    basis_quote="Акты освидетельствования скрытых работ", **norm)
        self.assertEqual(self.m()["АОСР|W-ТР"]["requirement"], "требуется_выяснить", "тот же пункт — не исключение")
        self.decide("АОСР|W-ТР", "не_требуется", basis_clause="344/пр|состав|4", basis_ref="344/пр состав п. 4",
                    basis_quote="устранение недостатков в которых невозможно без разборки", **norm)
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual(r["requirement"], "требуется_выяснить", "цитата без формулировки исключения")
        self.assertIn("формулировки исключения", r["basis"]["decision"]["exception"])

    def rd_text(self, text, page=1, key="1"):
        self.c.load({"text_blocks": [{"key": f"TB_РД_{key}", "doc": "РД-ЭС", "page": page, "zone": "Z", "field_path": "прим",
                                      "text_raw": text, "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]}]})
        self.assertGreaterEqual(self.s.one("SELECT F FROM text_block WHERE key=?", (f"TB_РД_{key}",))["F"], 2)

    EXC = dict(basis_quote="Освидетельствование разработки траншеи отдельным актом не требуется", basis_page=1,
               basis_applies_to="W-ТР", basis_condition="безусловно")

    # R02
    def test_lawful_exclusion_closes_issue_same_id(self):
        """Изменено в P0.2.3c (R03) и P0.2.3d (R04): законное исключение — требование основано на типовых значениях
        профиля; решение ссылается на положение РД, прочитанное текстовым слоем (F≥2), с дословной цитатой."""
        self.ready()
        self.absent("АОСР|W-ТР")
        first = self.run_issues()["АОСР|W-ТР"]
        self.rd_text("Примечание 4. Освидетельствование разработки траншеи отдельным актом не требуется (синт.).")
        self.decide("АОСР|W-ТР", "не_требуется", **self.EXC)
        self.assertEqual(MX.verify_absent(self.s, {"field": "АОСР|W-ТР"})[0], "УСТРАНЕНО")
        after = self.run_issues()["АОСР|W-ТР"]
        self.assertEqual((after["id"], after["status"]), (first["id"], "не_воспроизводится"))

    def test_not_required_by_profile_defaults_is_not_proof(self):
        self.ready()
        r = self.m()["АОСР|W-ОТКР"]
        self.assertEqual((r["requirement"], r["confidence"]), ("не_требуется", "средняя"))
        self.assertEqual(MX.verify_absent(self.s, {"field": "АОСР|W-ОТКР"})[0], "НЕ_ДОКАЗАНО")

    def test_reopen_and_close_keep_id_and_history(self):
        self.ready()
        self.absent("АОСР|W-ТР")
        first = self.run_issues()["АОСР|W-ТР"]
        self.changed_profile()                          # профиль изменён, не утверждён: требуемость неопределённа
        self.assertEqual(self.run_issues()["АОСР|W-ТР"]["status"], "требует_повторной_проверки")
        self.approve()                                  # утверждён снова: требование восстановлено
        again = self.run_issues()["АОСР|W-ТР"]
        self.assertEqual((again["id"], again["status"]), (first["id"], "открыто"))
        self.link("АОСР|W-ТР", "АОСР-1")                # документ представлен позже, связь подтверждена
        done = self.run_issues()["АОСР|W-ТР"]
        self.assertEqual((done["id"], done["status"]), (first["id"], "не_воспроизводится"))
        hist = [h["new"] for h in self.s.q("SELECT new FROM issue_history WHERE issue_id=? AND field='status' "
                                            "ORDER BY id", (first["id"],))]
        self.assertEqual(hist[-3:], ["требует_повторной_проверки", "открыто", "не_воспроизводится"])

    def test_row_no_longer_built_is_not_resolution(self):
        self.ready()
        self.absent("АОСР|W-ТР")
        first = self.run_issues()["АОСР|W-ТР"]
        self.changed_profile(drop_type="траншея")       # сопоставление: траншея больше не входит в правило АОСР
        self.approve()
        self.assertNotIn("АОСР|W-ТР", self.m())
        v, why = MX.verify_absent(self.s, {"field": "АОСР|W-ТР"})
        self.assertEqual(v, "НЕ_ДОКАЗАНО")
        self.assertIn("больше не строится", why)
        self.assertEqual(self.run_issues()["АОСР|W-ТР"]["id"], first["id"])
        self.assertEqual(self.run_issues()["АОСР|W-ТР"]["status"], "требует_повторной_проверки")

    def test_rule_removed_from_profile_is_not_resolution(self):
        self.ready()
        self.absent("АОСР|W-ТР")
        self.run_issues()
        self.changed_profile(drop_rule="АОСР")
        self.assertEqual(MX.verify_absent(self.s, {"field": "АОСР|W-ТР"})[0], "НЕ_ДОКАЗАНО")


class X9_DecisionBasis(Base):
    """P0.2.3c (R03): решение инженера по строке — проверяемое основание, B3 не присваивается автоматически,
    конфликт с требованием, установленным документами, сохраняется; ID и история решений сохраняются."""
    HIGH, absent = X7_AuditFixes.HIGH, X7_AuditFixes.absent
    decide = X8_AuditFixes2.decide

    def test_negative_decision_needs_checkable_basis(self):
        self.ready()
        for kw, msg in (({"basis_type": ""}, "basis_type"), ({"basis_ref": ""}, "basis_ref"),
                        ({"basis_doc": ""}, "basis_doc"), ({"basis_doc": "НЕТ-ТАКОГО"}, "нет в описи"),
                        ({"basis_type": "норма_отсылка", "basis_doc": ""}, "basis_clause"),
                        ({"basis_type": "норма_отсылка", "basis_doc": "", "basis_clause": "344/пр|состав|99"}, "не найден")):
            with self.assertRaisesRegex(PtoError, msg):
                self.decide("АОСР|W-ТР", "не_требуется", **kw)

    def test_documented_B3_not_cancelled_by_project_decision(self):
        self.ready(extra=self.HIGH)
        self.absent("АОСР|W-ТР")
        first = self.run_issues()["АОСР|W-ТР"]
        self.assertEqual(first["klass"], "НАРУШЕНИЕ")
        self.decide("АОСР|W-ТР", "не_требуется")
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual((r["requirement"], r["basis"]["path"]), ("требуется_выяснить", "конфликт источников"))
        self.assertEqual(r["basis"]["norm"]["B"], 3)
        self.assertEqual(r["basis"]["decision"]["doc"], "РД-ЭС")
        self.assertEqual(MX.verify_absent(self.s, {"field": "АОСР|W-ТР"})[0], "НЕ_ДОКАЗАНО")
        again = self.run_issues()["АОСР|W-ТР"]
        self.assertEqual((again["id"], again["status"]), (first["id"], "требует_повторной_проверки"))
        n = self.s.one("SELECT COUNT(*) AS n FROM mx_decision WHERE row_key='АОСР|W-ТР'")["n"]
        self.decide("АОСР|W-ТР", "требуется", basis_type="сам_документ", basis_doc="", basis_clause="344/пр|состав|3")
        self.assertEqual(self.s.one("SELECT COUNT(*) AS n FROM mx_decision WHERE row_key='АОСР|W-ТР'")["n"], n + 1,
                         "история решений сохраняется")
        self.assertEqual(self.m()["АОСР|W-ТР"]["requirement"], "требуется")

    def test_unverified_decision_gets_no_B3(self):
        """Решение без проверяемой ссылки (как прежние записи без документа) — уверенность «средняя», не B3:
        не закрывает замечание и не создаёт нарушения."""
        self.ready()
        self.absent("АОСР|W-ТР")
        first = self.run_issues()["АОСР|W-ТР"]
        with self.s.tx("test.legacy_decision", ENG):   # прежняя запись: «не требуется» только с текстом причины
            self.s.insert("mx_decision", {"id": self.s.next_id("mx_decision", "MXD-"), "row_key": "АОСР|W-ТР", "decision": "не_требуется",
                                          "basis_type": "", "basis_ref": "", "reason": "считаю так", "actor": ENG,
                                          "date": "04.11.2026", "fp": MX._rule_sha(MX._split_row(self.s, "АОСР|W-ТР")[0]),
                                          "status": "действует"})
        r = self.m()["АОСР|W-ТР"]
        # изменено в P0.2.3d (R04): прежняя запись без цитаты исключения больше не даёт «не требуется» даже со средней
        # уверенностью — исключение не подтверждено, строка «требуется выяснить»
        self.assertEqual((r["requirement"], r["basis"]["path"], r["basis"]["B"]),
                         ("требуется_выяснить", "исключение не подтверждено", None))
        self.assertEqual(MX.verify_absent(self.s, {"field": "АОСР|W-ТР"})[0], "НЕ_ДОКАЗАНО")
        self.assertEqual(self.run_issues()["АОСР|W-ТР"]["id"], first["id"])
        self.decide("АОСР|W-ТР", "требуется", basis_doc="")           # «требуется» без документа — не B3
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual((r["requirement"], r["confidence"]), ("требуется", "средняя"))
        self.assertNotEqual(self.run_issues()["АОСР|W-ТР"]["klass"], "НАРУШЕНИЕ")


class X10_ExceptionContent(Base):
    """P0.2.3d (R04): существование документа или пункта и B3 не доказывают исключение — проверяется содержание
    (цитата в источнике, формулировка исключения), относимость к строке и выполнение условия."""
    HIGH, absent = X7_AuditFixes.HIGH, X7_AuditFixes.absent
    decide, rd_text, EXC = X8_AuditFixes2.decide, X8_AuditFixes2.rd_text, X8_AuditFixes2.EXC

    def test_R04b_inventory_document_without_verified_exception_cannot_close_question(self):
        """Воспроизведение R04b по описанию аудита P0.2.3c (тест с этим именем указан в журнале аудитора, но в
        переданном файле отсутствует): требование по типовым значениям, РД в описи, ссылка «п. 999» без положения."""
        self.ready()
        self.absent("АОСР|W-ТР")
        first = self.run_issues()["АОСР|W-ТР"]
        self.decide("АОСР|W-ТР", "не_требуется", basis_ref="РД-ЭС п. 999")
        r = self.m()["АОСР|W-ТР"]
        self.assertNotEqual(r["requirement"], "не_требуется")
        self.assertEqual(MX.verify_absent(self.s, {"field": "АОСР|W-ТР"})[0], "НЕ_ДОКАЗАНО")
        again = self.run_issues()["АОСР|W-ТР"]
        self.assertEqual((again["id"], again["status"]), (first["id"], "требует_повторной_проверки"))

    def test_each_content_check(self):
        self.ready()
        self.rd_text("Примечание 4. Освидетельствование разработки траншеи отдельным актом не требуется (синт.).")
        self.rd_text("Траншею разрабатывать вручную вблизи коммуникаций (синт.).", key="2")
        cases = (({"basis_quote": "Освидетельствование засыпки отдельным актом не требуется"}, "нет текстового блока"),
                 ({"basis_page": 2}, "нет текстового блока"),
                 ({"basis_quote": "Траншею разрабатывать вручную вблизи коммуникаций"},
                  "формулировки исключения"),
                 ({"basis_applies_to": "W-КЛ"}, "относится к «W-КЛ»"),
                 ({"basis_condition": "скрываемость=нет"}, "условие исключения"),
                 ({"basis_quote": ""}, "цитата"))
        for kw, why in cases:
            self.decide("АОСР|W-ТР", "не_требуется", **{**self.EXC, **kw})
            r = self.m()["АОСР|W-ТР"]
            self.assertEqual(r["requirement"], "требуется_выяснить", kw)
            self.assertIn(why, r["basis"]["decision"]["exception"], kw)
        self.decide("АОСР|W-ТР", "не_требуется", **{**self.EXC, "basis_applies_to": "траншея"})
        self.assertEqual(self.m()["АОСР|W-ТР"]["requirement"], "не_требуется", "вид работы — допустимая относимость")

    def test_condition_must_be_established_by_documents(self):
        self.ready(extra=[{"target": "W-ТР", "attr": "грунт", "value": "скальный", "source_kind": "РД",
                           "source_ref": "РД-ЭС"}])
        self.rd_text("Освидетельствование разработки траншеи отдельным актом не требуется в скальном грунте (синт.).")
        exc = {**self.EXC, "basis_quote": "Освидетельствование разработки траншеи отдельным актом не требуется в скальном грунте",
               "basis_condition": "грунт=скальный"}
        self.decide("АОСР|W-ТР", "не_требуется", **exc)
        self.assertEqual(self.m()["АОСР|W-ТР"]["requirement"], "не_требуется")
        self.decide("АОСР|W-ТР", "не_требуется", **{**exc, "basis_condition": "грунт=песчаный"})
        self.assertEqual(self.m()["АОСР|W-ТР"]["requirement"], "требуется_выяснить")

    def test_norm_quote_must_be_in_clause_text(self):
        self.ready()
        self.decide("АОСР|W-ТР", "не_требуется", basis_type="норма_отсылка", basis_doc="", basis_clause="344/пр|состав|4",
                    basis_ref="344/пр состав п. 4", basis_quote="Акты освидетельствования траншей не требуются",
                    basis_applies_to="W-ТР", basis_condition="безусловно")
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual(r["requirement"], "требуется_выяснить")
        self.assertIn("не найдена в тексте пункта", r["basis"]["decision"]["exception"])

    def test_condition_by_profile_default_is_not_established(self):
        self.ready()
        self.rd_text("Освидетельствование скрываемой разработки траншеи отдельным актом не требуется (синт.).")
        self.decide("АОСР|W-ТР", "не_требуется", **{**self.EXC, "basis_condition": "скрываемость=да",
                    "basis_quote": "Освидетельствование скрываемой разработки траншеи отдельным актом не требуется"})
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual(r["requirement"], "требуется_выяснить")
        self.assertIn("типовое значение профиля", r["basis"]["decision"]["exception"])

    def test_verified_doc_exception_still_cannot_cancel_documented_norm(self):
        self.ready(extra=self.HIGH)
        self.rd_text("Примечание 4. Освидетельствование разработки траншеи отдельным актом не требуется (синт.).")
        self.decide("АОСР|W-ТР", "не_требуется", **self.EXC)
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual((r["requirement"], r["basis"]["path"]), ("требуется_выяснить", "конфликт источников"))

    def test_new_document_version_invalidates_exception(self):
        self.ready()
        self.rd_text("Примечание 4. Освидетельствование разработки траншеи отдельным актом не требуется (синт.).")
        self.decide("АОСР|W-ТР", "не_требуется", **self.EXC)
        self.assertEqual(self.m()["АОСР|W-ТР"]["requirement"], "не_требуется")
        d = self.s.one("SELECT id FROM document WHERE lineage_key='РД-ЭС'")
        with self.s.tx("test.newversion", ENG):
            self.s.update("document", d["id"], {"current_dv": "DV-НОВАЯ"})
        self.assertEqual(self.m()["АОСР|W-ТР"]["requirement"], "требуется_выяснить", "положение прежней версии РД")


class X5_ElectronicFormats(Base):
    def fmt(self, extra):
        self.profile()
        self.obj(extra=extra)
        return {r["document"]: r for r in MX.build(self.s)["форматы"]}

    def test_paper_or_unknown_form_not_checked(self):
        f = self.fmt([])
        self.assertTrue(all(r["status"] == "не_применимо" for r in f.values()))

    def test_model_format_by_edition_on_legal_date(self):
        e = lambda d, a, v: {"target": d, "attr": a, "value": v, "source_kind": "инженер"}  # noqa: E731
        f = self.fmt([e(MX.OBJECT, "форма_ведения_ИД", "электронная"), e(MX.OBJECT, "xml_схема", "нет"),
                      e("ЦИМ-1", "назначение_файла", "цифровая_информационная_модель"), e("ЦИМ-1", "дата_документа", "05.03.2026"),
                      e("ЦИМ-2", "назначение_файла", "цифровая_информационная_модель"), e("ЦИМ-2", "дата_документа", "05.03.2026"),
                      e("АОСР-1", "назначение_файла", "текст_с_формулами_или_графикой"), e("АОСР-1", "дата_документа", "15.02.2026"),
                      e("АОСР-2", "назначение_файла", "цифровая_информационная_модель"), e("АОСР-2", "дата_документа", "15.02.2026"),
                      e("ЦИМ-3", "назначение_файла", "цифровая_информационная_модель"), e("ЦИМ-3", "дата_документа", "05.03.2026"),
                      e("ЦММ-1", "назначение_файла", "инженерная_цифровая_модель_местности"), e("ЦММ-1", "дата_документа", "05.03.2026"),
                      e("ЦММ-2", "назначение_файла", "инженерная_цифровая_модель_местности"), e("ЦММ-2", "дата_документа", "05.03.2026")])
        self.assertEqual(f["ЦММ-1"]["status"], "соответствует", "LandXML по содержимому")
        self.assertEqual(f["ЦММ-2"]["status"], "требуется_выяснить", "xml без LandXML — не по расширению")
        self.assertEqual(f["ЦИМ-3"]["status"], "требуется_выяснить", "расширение ifc без содержимого IFC")
        self.assertEqual(f["ЦИМ-1"]["status"], "соответствует")
        self.assertEqual(f["ЦИМ-2"]["status"], "требуется_выяснить", "pdf как модель — открытость формата проверяет инженер")
        self.assertIn("открытой", " ".join(f["ЦИМ-2"]["reasons"]))
        self.assertEqual(f["АОСР-1"]["status"], "соответствует")
        self.assertEqual(f["АОСР-2"]["status"], "не_применимо", "до 01.03.2026 подпункта «в» нет")
        self.assertIn("модель не требуется", " ".join(f["АОСР-2"]["reasons"]))
        self.assertEqual(f["РД-ЭС"]["status"] if "РД-ЭС" in f else "нет", "нет", "только документы ИД")

    def test_no_legal_date_no_edition(self):
        e = lambda d, a, v: {"target": d, "attr": a, "value": v, "source_kind": "инженер"}  # noqa: E731
        f = self.fmt([e(MX.OBJECT, "форма_ведения_ИД", "электронная"), e(MX.OBJECT, "xml_схема", "нет"),
                      e("ЦИМ-1", "назначение_файла", "цифровая_информационная_модель")])
        self.assertEqual(f["ЦИМ-1"]["status"], "требуется_выяснить")
        self.assertIn("дата", " ".join(f["ЦИМ-1"]["reasons"]))

    def test_no_model_rows_are_generated(self):
        self.ready()
        self.assertFalse([r for r in MX.build(self.s)["строки"] if "модел" in r["title"].lower() or r["doc_kind"] == "ЦИМ"])


class X6_Migration6to7(unittest.TestCase):
    """Схема 7 — только новые таблицы mx_*; база схемы 6 (код тега p0.2.2n, с настоящей нормативной базой)
    мигрирует без изменения прежних событий, замечаний и нормативного реестра; профиль загружается после миграции."""
    def test_v6_to_v7(self):
        import hashlib, shutil, sqlite3, tempfile
        from pathlib import Path
        from pto_core import migrate as MG, SCHEMA_VERSION, norms as N
        from pto_core.store import Store
        fx = H.ROOT / "tests" / "data" / "v6_проверка"
        info = json.loads((fx / "fixture.json").read_text(encoding="utf-8"))
        self.assertEqual(info["тег"], "p0.2.2n")
        for n, h in info["файлы"].items():
            self.assertEqual(hashlib.sha256((fx / n).read_bytes()).hexdigest(), h, n)
        tmp = Path(tempfile.mkdtemp(prefix="pto14_mig7_"))
        try:
            for n in ("pto.db", "anchors.log"):
                shutil.copyfile(fx / n, tmp / n)
            old = sqlite3.connect(str(fx / "pto.db"))
            ev = old.execute("SELECT seq, hash FROM event ORDER BY seq").fetchall()
            issues = old.execute("SELECT id, klass, status FROM issue ORDER BY id").fetchall()
            texts = old.execute("SELECT id, status, text FROM norm_text ORDER BY id").fetchall()
            old.close()
            with self.assertRaisesRegex(PtoError, "migrate-schema"):
                Store.open(tmp)
            with self.assertRaisesRegex(PtoError, "не является"):
                MG.migrate(tmp, "агент")
            rep = MG.migrate(tmp, ENG)
            self.assertEqual(rep["схема"], f"6 → {SCHEMA_VERSION}")
            s = Store.open(tmp)
            try:
                self.assertTrue(s.verify_log()["целостность_подтверждена"])
                self.assertEqual([tuple(r) for r in s.con.execute("SELECT seq, hash FROM event ORDER BY seq")][:len(ev)],
                                 [tuple(r) for r in ev])
                self.assertEqual([tuple(r) for r in s.con.execute("SELECT id, klass, status FROM issue ORDER BY id")],
                                 [tuple(r) for r in issues])
                self.assertEqual([tuple(r) for r in s.con.execute("SELECT id, status, text FROM norm_text ORDER BY id")],
                                 [tuple(r) for r in texts])
                with s.tx("mx.profile", ENG):
                    MX.load_profile(s, copy.deepcopy(PROFILE), ENG)
                self.assertEqual(MX.build(s)["сводка"]["строк"], 0, "работ объекта нет — строк нет")
                cid = N.clause_id(s, "344/пр", "состав", "3")
                self.assertEqual(N.clause_level(s, cid, ["10.04.2026"], "")["B"], 2)
            finally:
                s.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
