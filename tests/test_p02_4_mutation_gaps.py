"""P0.2.4: тесты, закрывающие пробелы, выявленные исправленным мутационным контролем (база чистая, «поймана» —
только по тестам, упавшим сверх базы). До исправления эти мутации считались пойманными из-за трёх тестов, падавших
в любой копии. Каждый тест проверяет поведение, которое соответствующая мутация ломает."""
import json, sqlite3, unittest
import helpers as H
import test_p01_fix as T1
import test_p02_1 as T21
import test_p02_2_fix as T22
import test_p02_3_matrix as TM
from pto_core import findings as FI, matrix as MX, provenance as P, facts as F, norms as N
from pto_core.util import PtoError


class G1_ContradictoryReferenceNotProof(unittest.TestCase):
    """М45: эталонные источники (F2) противоречат друг другу — исправление не доказано (НЕ_ДОКАЗАНО), даже если
    новое значение совпадает с одним из них."""
    def test_contradictory_F2_references(self):
        c = H.Case()
        try:
            c.full(second_reading=True)
            iid = c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")[0]["id"]
            c.load({"evidence": [{"key": "r1", "doc": "РД-СПЕЦ", "page": 1, "zone": "спец", "quote_raw": "ЛСЭ-300", "method": "ocr"},
                                 {"key": "r2", "doc": "РД-СПЕЦ", "page": 1, "zone": "спец", "quote_raw": "ЛСЭ-300",
                                  "method": "текстовый_слой"}],
                    "facts": [{"key": "rd-other", "doc": "РД-СПЕЦ", "subject": "лента_сигнальная", "attribute": "марка",
                               "value_raw": "ЛСЭ-300", "evidence": ["r1", "r2"], "field_path": "спецификация",
                               "link_level": 2, "link_basis": "позиция"}]})
            self.assertGreaterEqual(c.s.one("SELECT F FROM fact WHERE key='rd-other'")["F"], 2)
            c.load({"documents": [{"lineage_key": "АОСР-4", "versions": [{"file": "03_ИД/Комплект_синт.pdf", "page_from": 8,
                                                                           "page_to": 9, "content_fp": "v2"}]}],
                    "evidence": [{"key": "o1", "doc": "АОСР-4", "page": 1, "zone": "п3", "quote_raw": "ЛСЭ-400", "method": "ocr"},
                                 {"key": "o2", "doc": "АОСР-4", "page": 1, "zone": "п3", "quote_raw": "ЛСЭ-400",
                                  "method": "текстовый_слой"}],
                    "facts": [{"key": "fix2", "doc": "АОСР-4", "subject": "лента_сигнальная", "attribute": "марка",
                               "value_raw": "ЛСЭ-400", "evidence": ["o1", "o2"], "field_path": "п3.материал",
                               "link_level": 2, "link_basis": "позиция"}]})
            c.cross()
            st = c.s.get("issue", iid)["status"]
            self.assertEqual(st, "требует_повторной_проверки", st)
            why = c.s.q("SELECT reason FROM issue_history WHERE issue_id=? ORDER BY id DESC LIMIT 1", (iid,))[0]["reason"]
            self.assertIn("противоречат", why)
        finally:
            c.close()


class G2_Provenance(T21.Base):
    def test_model_run_not_independent_even_with_other_tool_and_channel(self):
        """М53: чтение моделью не является независимым инструментальным чтением — проверка в independent()."""
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk()])
        self.reg("V", "vision-model", "визуально_модель", [self.blk()])
        ok, why = P.independent(self.s, P.run_by_key(self.s, "L")["id"], P.run_by_key(self.s, "V")["id"])
        self.assertFalse(ok)
        self.assertIn("модел", why)

    def test_binding_fingerprint_detects_changed_zone(self):
        """М58: изменение поля, которое проверяет только отпечаток привязки (зона), обнаруживается."""
        self.layer_and_ocr()
        self.assertEqual(self.fact("f", [self.ev("e1", "L"), self.ev("e2", "O")]), 2)
        con = sqlite3.connect(str(self.c.case / "pto.db"))
        con.execute("UPDATE evidence SET zone='Z-изменена' WHERE key='e1'")
        con.commit()
        con.close()
        e = self.s.one("SELECT * FROM evidence WHERE key='e1'")
        ok, why = P.check_binding(self.s, e)
        self.assertFalse(ok)
        self.assertIn("отпечаток привязки", why)


class G3_SelfReviewRejected(TM.Base):
    def test_engineer_cannot_decide_on_own_observation(self):
        """М38: инженер, выполнивший прогон, не может принять решение по своему наблюдению."""
        self.ready()
        rid, props = MX.run(self.s, actor=TM.ENG)
        FI.process(self.s, rid, props, {"rules": [MX.RULE], "lineages": []})
        iss = self.s.one("SELECT id FROM issue WHERE rule=? LIMIT 1", (MX.RULE,))
        with self.assertRaisesRegex(PtoError, "самопроверка"):
            FI.decide(self.s, iss["id"], TM.ENG, "ОТКЛОНЕНО", "не нужен", "05.11.2026")


class G4_Matrix(TM.Base):
    def test_profile_defaults_not_applied_without_approval_even_for_coded_work(self):
        """М107: вид работы по коду (подтверждён), профиль не утверждён — типовые значения не применяются."""
        self.profile()
        self.tx(MX.load, {"targets": [{"key": "W-К", "name": "Работа по коду", "work_type": "траншея",
                                       "source_kind": "РД", "source_ref": "РД-ЭС"}]})
        r = self.m()["АОСР|W-К"]
        cond = {c["attr"]: c for c in r["conditions"]}
        self.assertIsNone(cond["скрываемость"]["value"])
        self.assertIn("не утверждён", cond["скрываемость"]["source"])

    def test_contradicting_explicit_sources_force_clarification(self):
        """М114: противоречие явных источников (один требует, другой нет) переводит строку в «требуется выяснить»,
        даже если условия правила выполнены."""
        self.ready(extra=X7HIGH)
        self.assertEqual(self.m()["АОСР|W-ТР"]["requirement"], "требуется")
        for key, req in (("S-ДА", True), ("S-НЕТ", False)):
            self.tx(MX.add_req_source, {"key": key, "kind": "проект", "lineage_key": "РД-ЭС", "ref": f"РД {key}",
                                        "items": [{"doc_kind": "АОСР", "target": "W-ТР", "required": req}]})
        r = self.m()["АОСР|W-ТР"]
        self.assertTrue(any("противоречат" in d for d in r["disputes"]))
        self.assertEqual(r["requirement"], "требуется_выяснить")

    def test_short_quote_is_not_an_exception(self):
        """М162: слишком короткая цитата (даже найденная в тексте и с формулировкой) не подтверждает исключение."""
        self.ready()
        self.c.load({"text_blocks": [{"key": "TB_К", "doc": "РД-ЭС", "page": 1, "zone": "Z", "field_path": "прим",
                                      "text_raw": "Освидетельствование траншеи не требуется (синт.).",
                                      "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]}]})
        self.tx(MX.decide_row, {"row": "АОСР|W-ТР", "decision": "не_требуется", "basis_type": "проект", "basis_doc": "РД-ЭС",
                                "basis_ref": "РД", "basis_quote": "не требу", "basis_page": 1, "basis_applies_to": "W-ТР",
                                "basis_condition": "безусловно", "reason": "р"})
        r = self.m()["АОСР|W-ТР"]
        self.assertEqual(r["requirement"], "требуется_выяснить")
        self.assertIn("цитата", r["basis"]["decision"]["exception"])


X7HIGH = TM.X7_AuditFixes.HIGH


class G5_ObligationRecheckedAtEvaluation(T22.Base2):
    def test_document_force_changed_after_confirmation(self):
        """М91: применимость подтверждена для обязательного документа; если позже документ отмечен добровольным —
        B3 по «сам документ» больше не даётся (проверка при вычислении, а не только при подтверждении)."""
        self.ready2(reg=T22.reg2(force="обязательный"))
        with self.s.tx("a", "инженер"):
            N.confirm_applicability(self.s, {"doc": "СИНТ-СП", "no": "6", "dates": ["10.10.2026"], "scope": ["прокладка КЛ"],
                                             "condition": "к", "reason": "р"}, "инженер")
        self.assertEqual(self.lv("6")["B"], 3)
        d = self.s.one("SELECT id FROM norm_doc WHERE key='СИНТ-СП'")
        with self.s.tx("t", "инженер"):
            self.s.update("norm_doc", d["id"], {"force": "добровольный"})
        self.assertLess(self.lv("6")["B"], 3)


if __name__ == "__main__":
    unittest.main()
