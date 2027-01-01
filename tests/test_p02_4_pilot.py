"""P0.2.4: прогон на копии пилота — только после фиксации эталона; построчная оценка.

Реальный пилот и его подготовленный вход (pilot_input_v0.3.json) здесь НЕ используются: результат матрицы на них не
должен быть известен до фиксации эталона. Проверяются шлюз, механика прогона на синтетическом объекте с другими
ключами и правила оценки на заданных состояниях."""
import hashlib, json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
import helpers as H

sys.path.insert(0, str(H.ROOT / "tools"))
import pilot_p024 as PP  # noqa: E402
import etalon_freeze as EF  # noqa: E402
import test_p02_4_freeze as TF  # noqa: E402

PILOT = H.ROOT / "tools" / "pilot_p024.py"
FREEZE = H.ROOT / "tools" / "etalon_freeze.py"
ETALON = H.ROOT / "etalon" / "p0.2.4" / "etalon_ЭОМ_КЛ_v0.3.json"


def sh(b):
    return hashlib.sha256(b).hexdigest()


class P1_GateAndRun(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="pto14_pilot_t_"))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def call(self, frozen, pilot, inp):
        return subprocess.run([sys.executable, "-I", "-B", str(PILOT), "run", "--frozen", str(frozen), "--pilot", str(pilot),
                               "--input", str(inp), "--out", str(self.d / "out")], capture_output=True,
                              encoding="utf-8", errors="replace", timeout=600)

    def test_refuses_without_frozen_etalon(self):
        p = self.call(self.d / "нет.json", self.d, H.ROOT / "etalon" / "p0.2.4" / "pilot_input_v0.3.json")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("не зафиксирован", p.stderr + p.stdout)
        self.assertFalse((self.d / "out").exists())

    def freeze_synthetic(self, files):
        """Копия эталона v0.3 с SHA-256 синтетических файлов, зафиксированная по полной синтетической рецензии."""
        e = json.loads(ETALON.read_text(encoding="utf-8"))
        for s in e["источники"]:
            if s.get("sha256"):
                s["sha256"] = sh(files[s["файл"]])
        et = self.d / ETALON.name
        et.write_text(json.dumps(e, ensure_ascii=False, indent=1), encoding="utf-8")
        fr = TF.F01_FreezeNeedsReview("test_complete_review_freezes_with_hashes")
        fr.d, fr.et, fr.e = self.d, et, e
        a = json.loads((H.ROOT / "etalon" / "p0.2.4" / "reviewer" / "form_A_blind.json").read_text(encoding="utf-8"))
        a["рецензент"] = "рецензент (синт.)"
        a["логические_документы_сводного_PDF"] = [{"страницы": "1", "вид": "АОСР"}]
        fr.a_path = self.d / "part_A.json"
        fr.a_path.write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
        code, exists, text = fr.run_freeze(fr.review())
        self.assertEqual(code, 0, text)
        return self.d / "frozen" / "measurable_v0.3.json"

    def test_run_on_synthetic_object(self):
        e = json.loads(ETALON.read_text(encoding="utf-8"))
        files = {s["файл"]: f"%PDF-1.4 синтетика {i}".encode("utf-8") for i, s in enumerate(e["источники"]) if s.get("sha256")}
        pilot = self.d / "пилот"
        for rel, b in files.items():
            (pilot / rel).parent.mkdir(parents=True, exist_ok=True)
            (pilot / rel).write_bytes(b)
        frozen = self.freeze_synthetic(files)
        komp = "03_Комплект_ИД_ЭОМ/Синтетический_комплект_ИД.pdf"
        inp = {"format": "pto-pilot-input/1", "утверждать_профиль": False,
               "documents": [{"lineage_key": "СИНТ-АКТ", "doc_type": "АОСР", "layer": "ИД", "number_raw": "1", "file": komp, "pages": [1, 2]},
                             {"lineage_key": "СИНТ-РД", "doc_type": "РД", "layer": "РД", "number_raw": "", "file": komp, "pages": [3, 3]}],
               "targets": [{"key": "T1", "name": "Разработка траншеи (синт.)", "source_kind": "акт", "source_ref": "СИНТ-АКТ"}],
               "attrs": [], "presence_candidates": [{"row": "АОСР|T1", "lineage_key": "СИНТ-АКТ"}],
               "negative_candidates": [{"row": "АОСР|T1", "lineage_key": "СИНТ-РД"}]}
        ip = self.d / "input.json"
        ip.write_text(json.dumps(inp, ensure_ascii=False), encoding="utf-8")
        p = self.call(frozen, pilot, ip)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        res = json.loads((self.d / "out" / "pilot_score.json").read_text(encoding="utf-8"))
        self.assertEqual(len(res["журнал_связей"]["отклонённые_связи"]), 1, "РД на строке АОСР отклонён")
        t = res["итог"]
        self.assertEqual(t["позиций"], sum(v for k, v in t.items() if k in
                                           ("верно", "пропуск", "ложное_замечание", "неподтверждённый_вывод", "не_измеряется")))
        self.assertEqual(t["нарушений"], 0)
        self.assertTrue((self.d / "out" / "pilot_score.md").is_file())
        # изменённый исходный файл после фиксации — прогон запрещён
        (pilot / komp).write_bytes("%PDF-1.4 другое".encode("utf-8"))
        p = self.call(frozen, pilot, ip)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("изменён", p.stderr + p.stdout)


class P2_Scoring(unittest.TestCase):
    """Правила оценки на заданных состояниях матрицы (без запуска)."""
    @classmethod
    def setUpClass(cls):
        cls.part = EF.measurable(json.loads(ETALON.read_text(encoding="utf-8")))

    def row(self, key, st="предоставлен_связь_не_подтверждена", docs=(), req="требуется_выяснить", conf="низкая", **kw):
        rule, target = key.split("|")
        return {"row": key, "rule": rule, "doc_kind": rule, "target": target, "requirement": req, "confidence": conf,
                "presence": {"status": st, "docs": list(docs)}, **kw}

    def by(self, res):
        return {r["позиция"]: r["категория"] for r in res["по_позициям"]}

    def test_categories(self):
        rows = [self.row("АОСР|W1", docs=["АОСР-1"]), self.row("АОСР|W3", st="предоставлен", docs=["АОСР-3"]),
                self.row("ДК|M-КАБ", st="предоставлен", docs=["СЕРТ-КАБ-ТР"]),
                self.row("АОСР|W6", docs=["АОСР-6"], req="требуется", conf="высокая"),
                self.row("АООК|W9")]
        issues = [{"row": "ОЖР|ОБЪЕКТ", "klass": "НАРУШЕНИЕ", "status": "открыто", "title": "отсутствует"}]
        log = {"отклонённые_связи": [{"кандидат": "negative_candidates"}], "принятые_связи": []}
        res = PP.score(self.part, {"строки": rows, "форматы": []}, issues, log)
        c = self.by(res)
        self.assertEqual(c["С:АОСР|W1=АОСР-1"], "верно")
        self.assertEqual(c["С:АОСР|W3=АОСР-3"], "неподтверждённый_вывод", "связь засчитана без инженера")
        self.assertEqual(c["С:АОСР|W4=АОСР-4"], "пропуск")
        self.assertEqual(c["С:ДК|M-КАБ=СЕРТ-КАБ-ТР, СЕРТ-КАБ-ПБ"], "неподтверждённый_вывод")
        self.assertEqual(c["С:АОСР|*=РД, смета, письмо 6212, план трассы"], "верно")
        chk = self.part["ИЗМЕРЯЕМЫЕ"]["требуемость_и_замечания"]
        pid = lambda sub: next(f"П:{i}" for i, x in enumerate(chk, 1) if sub in x["проверка"])  # noqa: E731
        self.assertEqual(c[pid("НАРУШЕНИЯ")], "ложное_замечание")
        self.assertEqual(c[pid("уверенностью «высокая»")], "неподтверждённый_вывод")
        self.assertEqual(c[pid("АООК")], "ложное_замечание")
        self.assertTrue(all(v == "не_измеряется" for k, v in c.items() if k[0] in "ФДИ"))
        self.assertIn("P1", " ".join(res["ограничения"]))

    def test_clean_state(self):
        rows = [self.row(f"АОСР|W{i}", docs=[f"АОСР-{i}"]) for i in (1, 3, 4, 5, 6)] + \
               [self.row(f"ДК|{m}", docs=[d]) for m, d in (("M-ПЕС", "ДЕКЛ-ПЕСОК"), ("M-ССД", "СЕРТ-ССД"),
                                                           ("M-ЛЕН", "СЕРТ-ЛЕНТА"), ("M-ПНД", "СЕРТ-ПНД"))] + \
               [self.row("ДК|M-КАБ", docs=["СЕРТ-КАБ-ТР"])]
        res = PP.score(self.part, {"строки": rows, "форматы": []}, [],
                       {"отклонённые_связи": [{"кандидат": "negative_candidates"}] * 4, "принятые_связи": []})
        self.assertEqual({v for k, v in self.by(res).items() if k[0] in "СП"}, {"верно"})


if __name__ == "__main__":
    unittest.main()
