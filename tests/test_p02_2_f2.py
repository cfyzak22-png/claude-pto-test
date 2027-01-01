"""P0.2.2, исправление приёмки P0.2.1: F2 не возникает из чтений РАЗНЫХ подполей одной страницы и зоны.

Место чтения — документ, страница, зона и поле блока вывода. Два чтения одного места — одно поле (или вложенные
поля, если более широкое чтение содержит значение ровно один раз). Чтение уровня зоны или родительского поля
подтверждает конкретное поле факта, только если значение встречается в нём ровно один раз (таблицы с
повторяющимися маркировками)."""
import unittest
import helpers as H  # noqa: F401  (пути проекта)
from pto_core import facts as F, provenance as P
from pto_core.util import PtoError
from test_p02_1 import Base, DOC


class F2_Subfields(Base):
    def test_case_from_acceptance_different_subfields_not_F2(self):
        """Воспроизведение приёмки: слой п3.материал.1, OCR п3.материал.2, одно значение, факт поля п3 — не F2."""
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk(zone="п3", field="п3.материал.1")])
        self.reg("O", "image-ocr", "ocr", [self.blk(zone="п3", field="п3.материал.2")])
        e1 = self.ev("e1", "L", zone="п3", field_path="п3.материал.1")
        e2 = self.ev("e2", "O", zone="п3", field_path="п3.материал.2")
        self.assertEqual(self.fact("f", [e1, e2], field_path="п3"), 1)

    def test_same_subfield_layer_and_ocr_F2(self):
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk(zone="п3", field="п3.материал.1")])
        self.reg("O", "image-ocr", "ocr", [self.blk(zone="п3", field="п3.материал.1")])
        e1 = self.ev("e1", "L", zone="п3", field_path="п3.материал.1")
        e2 = self.ev("e2", "O", zone="п3", field_path="п3.материал.1")
        self.assertEqual(self.fact("f", [e1, e2], field_path="п3"), 2)
        self.assertEqual(self.fact("f1", [e1, e2], field_path="п3.материал.1"), 2)

    def test_zone_level_ocr_confirms_field_read_only_if_value_unique(self):
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk(zone="п3", field="п3.материал")])
        self.reg("O", "image-ocr", "ocr", [self.blk("Лента ЛСЭ-777, сертификат 5", zone="п3")])
        e1 = self.ev("e1", "L", zone="п3", field_path="п3.материал")
        e2 = self.ev("e2", "O", zone="п3")
        self.assertEqual(self.fact("f", [e1, e2], field_path="п3.материал"), 2)

    def test_table_repeated_marking_zone_reads_not_F2_for_row(self):
        """Таблица: «ЛСЭ-777» в двух строках; оба чтения уровня таблицы не указывают, какая строка — не F2 для
        поля строки; для поля уровня зоны (значение есть в таблице) — F2."""
        text = "1 ЛСЭ-777 100 м; 2 ЛСЭ-777 60 м"
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk(text, zone="таблица")])
        self.reg("O", "image-ocr", "ocr", [self.blk(text, zone="таблица")])
        e1, e2 = self.ev("e1", "L", zone="таблица"), self.ev("e2", "O", zone="таблица")
        self.assertEqual(self.fact("row2", [e1, e2], field_path="таблица.стр2"), 1)
        self.assertEqual(self.fact("tab", [e1, e2], field_path="таблица"), 2)

    def test_table_repeated_marking_rows_read_separately(self):
        rows = [self.blk(zone="таблица", field="таблица.стр1"), self.blk(zone="таблица", field="таблица.стр2")]
        self.reg("L", "pdf-text", "текстовый_слой", rows)
        self.reg("O", "image-ocr", "ocr", rows)
        l1 = self.ev("l1", "L", zone="таблица", field_path="таблица.стр1")
        l2 = self.ev("l2", "L", zone="таблица", field_path="таблица.стр2")
        o1 = self.ev("o1", "O", zone="таблица", field_path="таблица.стр1")
        o2 = self.ev("o2", "O", zone="таблица", field_path="таблица.стр2")
        self.assertEqual(self.fact("cross", [l2, o1], field_path="таблица"), 1, "строка 2 слоя + строка 1 OCR")
        self.assertEqual(self.fact("r2", [l2, o2], field_path="таблица.стр2"), 2)
        self.assertEqual(self.fact("all", [l1, l2, o1, o2], field_path="таблица"), 2)

    def test_parent_field_read_with_repeated_value_does_not_confirm_child(self):
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk(zone="п3", field="п3.материал.2")])
        self.reg("O", "image-ocr", "ocr", [self.blk("ЛСЭ-777 / ЛСЭ-777", zone="п3", field="п3.материал")])
        e1 = self.ev("e1", "L", zone="п3", field_path="п3.материал.2")
        e2 = self.ev("e2", "O", zone="п3", field_path="п3.материал")
        self.assertEqual(self.fact("f", [e1, e2], field_path="п3.материал.2"), 1)

    def test_confirmation_requires_same_field(self):
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk(zone="п3", field="п3.материал.1")])
        self.reg("O", "image-ocr", "ocr", [self.blk(zone="п3", field="п3.материал.2"), self.blk("ЛСЭ-777", zone="п3")])
        with self.s.tx("t", "инженер"):
            F.add_text_block(self.s, {"key": "tb", "doc": DOC, "page": 1, "zone": "п3", "field_path": "п3.материал.1",
                                      "text_raw": "ЛСЭ-777", "method": "текстовый_слой", "reader_run": "L"})
        with self.assertRaisesRegex(PtoError, "того же места"):
            with self.s.tx("t", "читатель"):
                P.confirm(self.s, {"text_block": "tb", "reader_run": "O"}, "читатель")



class CriticDoesNotRaiseF(unittest.TestCase):
    """П. 3 задания P0.2.2: Review критика подтверждает вывод (C2), но не повышает достоверность извлечённого текста."""
    def test_review_changes_conclusion_not_F(self):
        from pto_core import findings as FI, gates as G
        c = H.Case()
        try:
            c.full(second_reading=True)
            s = c.s
            before = {r["key"]: r["F"] for r in s.q("SELECT key, F FROM fact")}
            tb_before = {r["key"]: r["F"] for r in s.q("SELECT key, F FROM text_block")}
            FI.submit_agent_proposals(s, [{"rule": "AGENT_CRIT", "kind": "violation", "docs": ["АОСР-1"], "field": "п7",
                                           "subject": "лоток_фасад", "attribute": "наименование", "facts": ["a1-p7"],
                                           "title": "очерёдность"}], "агент")
            iid = s.one("SELECT id FROM issue WHERE rule='AGENT_CRIT'")["id"]
            FI.review(s, iid, "критик", "НЕ_ОПРОВЕРГНУТО", "проанализированы первоисточники")
            self.assertEqual(G.effective_conclusion(s, G.current_proposal(s, s.get("issue", iid)), iid), "C2")
            self.assertEqual({r["key"]: r["F"] for r in s.q("SELECT key, F FROM fact")}, before)
            self.assertEqual({r["key"]: r["F"] for r in s.q("SELECT key, F FROM text_block")}, tb_before)
            self.assertEqual(s.one("SELECT COUNT(*) n FROM evidence WHERE source LIKE 'critic%'")["n"], 0)
        finally:
            c.close()


if __name__ == "__main__":
    unittest.main()
