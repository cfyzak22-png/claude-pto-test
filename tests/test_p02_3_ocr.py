"""P0.2.3: сравнение OCR (Windows.Media.Ocr, Tesseract 5 fast/best) — воспроизводимость и правила использования.

Результаты распознавания сохранены (tests/data/ocr_control/raw), поэтому тесты не требуют установленного Tesseract.
Проверяется: метрика воспроизводится из сохранённых чтений; выравнивание обнаруживает удалённое «не», изменённое
число и пропущенную марку; эталон синтетики не изменён; два OCR-чтения ОДНОГО изображения разными программами не
дают F2 (это не независимое подтверждение); вырезки визуальной сверки не меняют уровень B."""
import hashlib, json, sys, unittest
from pathlib import Path
import helpers as H
from test_p02_1 import Base

sys.path.insert(0, str(H.ROOT / "tools"))
import ocr_compare as OC  # noqa: E402

CTRL = H.ROOT / "tests" / "data" / "ocr_control"
RAW = CTRL / "raw"


class O1_Metrics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.off, cls.o1 = OC.eval_official(RAW)
        cls.syn, cls.o2, cls.gt = OC.eval_synth(RAW)

    def test_ground_truth_images_unchanged(self):
        for name, g in self.gt.items():
            self.assertEqual(hashlib.sha256((CTRL / g["file"]).read_bytes()).hexdigest(), g["sha256"], name)
        for f in RAW.glob("synth_*.json"):
            for p in json.loads(f.read_text(encoding="utf-8")):
                if "input_sha256" in p:
                    self.assertEqual(p["input_sha256"], self.gt[OC.file_stem(p["file"])]["sha256"], f.name)

    def test_result_reproducible(self):
        saved = json.loads((CTRL / "ocr_compare_expected.json").read_text(encoding="utf-8"))
        for e in OC.ENGINES:
            self.assertEqual(self.off[e]["итого"], saved["официальные_сканы"][e]["итого"], e)
            self.assertEqual(self.syn[e], saved["синтетика"][e], e)

    def test_tesseract_best_reads_order_number_windows_does_not(self):
        p1 = {e: next(r for r in self.off[e]["по_пунктам"] if r["пункт"] == "344/пр приказ п. 1") for e in OC.ENGINES}
        self.assertTrue(any("«1»" in x for x in p1["win"]["ошибки"]))
        self.assertFalse(any("«1»" in x for x in p1["tess_best"]["ошибки"]))

    def test_windows_drops_cable_mark_silently(self):
        ws = [w for w in self.gt["S1"]["words"]]
        i = next(i for i, w in enumerate(ws) if w["t"] == "ВВГнг(А)-LS")
        self.assertEqual(self.o2["win"][("S1", i)], "∅")
        self.assertIsNotNone(self.o2["tess_best"][("S1", i)], "у Tesseract — ошибка начертания, а не пропуск")

    def test_coincident_errors_exist(self):
        r = OC.coincident({e: {**{("o",) + k: v for k, v in self.o1[e].items()},
                               **{("s",) + k: v for k, v in self.o2[e].items()}} for e in OC.ENGINES}, "win", "tess_best")
        self.assertGreater(r["оба_ошибка_одинаковая"], 0, "совпадающие ошибки двух OCR не обнаруживаются сравнением")


class O2_Alignment(unittest.TestCase):
    G = "засыпка траншеи не допускается без освидетельствования 14.04.2026".split()

    def errors(self, T):
        pairs, ins, a, b = OC.semiglobal([OC.nt(w) for w in self.G], ["лишнее", "начало"] + [OC.nt(w) for w in T] + ["хвост"])
        return [self.G[gi] for gi, tj in pairs if tj is None or
                (["лишнее", "начало"] + [OC.nt(w) for w in T] + ["хвост"])[tj] != OC.nt(self.G[gi])], ins

    def test_exact_inside_context(self):
        self.assertEqual(self.errors(self.G), ([], 0))

    def test_deleted_negation_and_changed_date(self):
        T = [w for w in self.G if w != "не"]
        self.assertEqual(self.errors(T)[0], ["не"])
        T = [w if w != "14.04.2026" else "14.04.2025" for w in self.G]
        self.assertEqual(self.errors(T)[0], ["14.04.2026"])
        self.assertEqual(OC.cat("не"), "юридическое")
        self.assertEqual(OC.cat("14.04.2026"), "число_дата")

    def test_punctuation_tokens_ignored(self):
        self.assertFalse(OC._word("—"))
        self.assertTrue(OC._word("№"))


class O3_TwoOcrOfOneImageNotF2(Base):
    def test_windows_and_tesseract_same_place_not_F2(self):
        """Два разных OCR одного изображения — один источник чтения (изображение): F2 не возникает."""
        self.reg("W", "windows-ocr", "ocr", [self.blk(zone="п3", field="п3.материал.1")])
        self.reg("T", "tesseract", "ocr", [self.blk(zone="п3", field="п3.материал.1")])
        e1 = self.ev("e1", "W", zone="п3", field_path="п3.материал.1")
        e2 = self.ev("e2", "T", zone="п3", field_path="п3.материал.1")
        self.assertEqual(self.fact("f", [e1, e2], field_path="п3.материал.1"), 1)


class O4_VisualCheckDoesNotRaiseB(unittest.TestCase):
    def test_visual_list_is_pending_and_separate_from_registry(self):
        v = json.loads((H.ROOT / "profiles" / "basis" / "visual_check_p0.2.3.json").read_text(encoding="utf-8"))
        self.assertTrue(v["записи"])
        self.assertTrue(all(r["статус"] == "не_проверено" and not r["проверил"] for r in v["записи"]))
        p1 = next(r for r in v["записи"] if r["пункт"] == "344/пр приказ п. 1")
        self.assertIn("1", p1["нужно_внимание"])
        reg = json.loads((H.ROOT / "profiles" / "basis" / "registry_p0.2.2n.json").read_text(encoding="utf-8"))
        c = next(c for c in reg["clauses"] if c["doc"] == "344/пр" and c.get("part") == "приказ" and c["no"] == "1")
        self.assertNotIn("visual", json.dumps(c, ensure_ascii=False))


class O5_PathPortability(unittest.TestCase):
    """Пути в сохранённых чтениях записаны в Windows; имя страницы извлекается одинаково в Windows и Linux
    (аудит P0.2.3: Path(...).stem в Linux возвращал весь путь с «\\»)."""
    def test_windows_and_posix_paths_same_stem(self):
        for p, stem in (("C:\\PTO-AI\\tmp\\ocrcmp\\S1s.png", "S1s"), ("C:/PTO-AI/tmp/S2.png", "S2"),
                        ("/mnt/data/ocr/S1.png", "S1"), ("S2s.png", "S2s")):
            self.assertEqual(OC.file_stem(p), stem, p)
        self.assertEqual(OC.file_name("C:\\a\\b\\стр_27.png"), "стр_27.png")

    def test_saved_reads_map_to_ground_truth_pages(self):
        gt = json.loads((CTRL / "gt.json").read_text(encoding="utf-8"))["страницы"]
        for e in OC.ENGINES:
            self.assertEqual({OC.file_stem(p["file"]) for p in OC.load(RAW, "synth", e)}, set(gt), e)


if __name__ == "__main__":
    unittest.main()
