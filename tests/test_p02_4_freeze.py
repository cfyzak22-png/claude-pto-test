"""P0.2.4 (F01): фиксация измеряемой части эталона только по заполненной структурированной рецензии.

Все прогоны — во временной папке с копией эталона v0.3; оригиналы и эталоны в проекте не изменяются."""
import copy, hashlib, json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
import helpers as H

ETALON = H.ROOT / "etalon" / "p0.2.4" / "etalon_ЭОМ_КЛ_v0.3.json"
FREEZE = H.ROOT / "tools" / "etalon_freeze.py"
sys.path.insert(0, str(H.ROOT / "tools"))
import etalon_freeze as EF  # noqa: E402

ENGINEER, REVIEWER = "Петров П.П., главный инженер", "Сидорова С.С., инженер ПТО (сторонняя организация)"


class F01_FreezeNeedsReview(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="pto14_freeze_"))
        self.et = self.d / ETALON.name
        shutil.copyfile(ETALON, self.et)
        self.e = json.loads(self.et.read_text(encoding="utf-8"))
        a = json.loads((H.ROOT / "etalon" / "p0.2.4" / "reviewer" / "form_A_blind.json").read_text(encoding="utf-8"))
        a["рецензент"] = REVIEWER
        a["логические_документы_сводного_PDF"] = [{"страницы": "1–2", "вид": "АОСР", "номер": "1", "дата": "02.10.2026",
                                                   "к_какой_работе_или_материалу": "выемка грунта",
                                                   "уверенность": "достоверно", "как_прочитано": "текстовый слой"}]
        self.a_path = self.d / "part_A.json"
        self.a_path.write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def review(self, **over):
        r = EF.review_template(self.e, hashlib.sha256(self.et.read_bytes()).hexdigest())
        r["эталон"]["файл"] = self.et.name
        for s in r["источники_проверены"]:
            s["sha256_у_рецензента"] = next(x["sha256"] for x in self.e["источники"] if x["id"] == s["id"])
        r["рецензент"] = {"имя": REVIEWER, "организация": "сторонняя", "не_разработчик_эталона": True}
        r["часть_А"] = {"файл": self.a_path.name, "sha256": hashlib.sha256(self.a_path.read_bytes()).hexdigest(),
                        "сдана": "05.11.2026", "до_открытия_эталона": True}
        for p in r["позиции"]:
            p["статус"], p["как_прочитано"] = "верно", "совпадает с оригиналом"
        r["утверждение_инженера"] = {"имя": ENGINEER, "дата": "06.11.2026", "решение": "утверждено"}
        for k, v in over.items():
            v(r)
        return r

    def run_freeze(self, r, approved=ENGINEER, date="06.11.2026", keep=False):
        if not keep:   # каждый случай — с чистого состояния: прошлая фиксация не влияет на следующий
            shutil.rmtree(self.d / "frozen", ignore_errors=True)
        rp = self.d / "review.json"
        rp.write_text(json.dumps(r, ensure_ascii=False) if not isinstance(r, str) else r, encoding="utf-8")
        p = subprocess.run([sys.executable, "-I", "-B", str(FREEZE), "--etalon", str(self.et), "--review", str(rp),
                            "--approved-by", approved, "--date", date], capture_output=True, encoding="utf-8",
                           errors="replace", timeout=60)
        out = self.d / "frozen" / "measurable_v0.3.json"
        return p.returncode, out.exists(), p.stdout + p.stderr

    def assertBlocked(self, r, why, **kw):
        code, exists, text = self.run_freeze(r, **kw)
        self.assertNotEqual(code, 0, text)
        self.assertFalse(exists)
        self.assertIn(why, text)

    def test_complete_review_freezes_with_hashes(self):
        code, exists, text = self.run_freeze(self.review())
        self.assertEqual(code, 0, text)
        self.assertTrue(exists)
        m = json.loads((self.d / "frozen" / "measurable_v0.3.sha256.json").read_text(encoding="utf-8"))
        self.assertEqual(m["эталон_sha256"], hashlib.sha256(self.et.read_bytes()).hexdigest())
        self.assertEqual(m["часть_А_sha256"], hashlib.sha256(self.a_path.read_bytes()).hexdigest())
        self.assertEqual(m["источники_sha256"]["S-КОМПЛ"], "96e1b99f1f9694c904f401f9e9c8888f797e770990df19836a2e6a123fbccbc5")
        self.assertIn("не выполнялись", m["о_подписи"])
        code, exists, text = self.run_freeze(self.review(), keep=True)
        self.assertNotEqual(code, 0, "повторная фиксация той же версии запрещена")

    def test_each_gate_blocks(self):
        def pos(status):
            return lambda r: r["позиции"][0].update({"статус": status})
        cases = [
            ({"a": lambda r: r["эталон"].update({"sha256": "0" * 64})}, "другой версии"),
            ({"a": lambda r: r["источники_проверены"][0].update({"sha256_у_рецензента": "1" * 64})}, "SHA-256 у рецензента"),
            ({"a": lambda r: r["позиции"].pop()}, "не все измеряемые позиции"),
            ({"a": pos("не_проверено")}, "позиции не проверены"),
            ({"a": pos("неверно")}, "не разобрано"),
            ({"a": lambda r: (r["позиции"][0].update({"статус": "неверно"}), r["расхождения"].append(
                {"id": r["позиции"][0]["id"], "разбор": "ошибка_эталона", "решение": "исправить", "закрыто": True}))},
             "сначала новая версия эталона"),
            ({"a": lambda r: (r["позиции"][0].update({"статус": "неверно"}), r["расхождения"].append(
                {"id": r["позиции"][0]["id"], "разбор": "спорный_вопрос", "решение": "обсудить", "закрыто": True}))},
             "перенести позицию в УСЛОВНЫЕ"),
            ({"a": lambda r: (r["позиции"][0].update({"статус": "неверно"}), r["расхождения"].append(
                {"id": r["позиции"][0]["id"], "разбор": "ошибка_рецензента", "решение": "", "закрыто": False}))},
             "нужен разбор"),
            ({"a": lambda r: r["часть_А"].update({"файл": ""})}, "часть А (слепая) не приложена"),
            ({"a": lambda r: r["часть_А"].update({"sha256": "2" * 64})}, "SHA-256 части А"),
            ({"a": lambda r: r["часть_А"].update({"до_открытия_эталона": False})}, "до открытия эталона"),
            ({"a": lambda r: r["рецензент"].update({"имя": "Claude (разработчик)"})}, "независим от разработчика"),
            ({"a": lambda r: r["рецензент"].update({"не_разработчик_эталона": False})}, "независим от разработчика"),
            ({"a": lambda r: r["утверждение_инженера"].update({"решение": ""})}, "нет утверждения инженера"),
            ({"a": lambda r: r["рецензент"].update({"имя": ENGINEER})}, "одно лицо"),
        ]
        for over, why in cases:
            with self.subTest(why=why):
                self.assertBlocked(self.review(**over), why)
        self.assertBlocked(self.review(), "не совпадают с утверждением", approved="Кто-то другой")
        self.assertBlocked("Проверил, всё нормально.", "не является JSON")

    def test_partially_filled_part_A_blocks(self):
        a = json.loads(self.a_path.read_text(encoding="utf-8"))
        a["логические_документы_сводного_PDF"] = [{"страницы": "", "вид": ""}]
        self.a_path.write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
        self.assertBlocked(self.review(), "часть А не заполнена")

    def test_positions_cover_measurable_part(self):
        pos = EF.positions(self.e)
        m = EF.measurable(self.e)
        self.assertEqual(sum(1 for k in pos if k.startswith("Ф:")), len(m["факты"]))
        self.assertEqual(sum(1 for k in pos if k.startswith("Д:")), len(m["логические_документы"]))
        self.assertEqual(sum(1 for k in pos if k.startswith("С:")), len(m["ИЗМЕРЯЕМЫЕ"]["связи_документ_строка"]))
        self.assertFalse([k for k in pos if "УСЛОВН" in k])


if __name__ == "__main__":
    unittest.main()
