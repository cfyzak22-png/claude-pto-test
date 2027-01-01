"""P1-MVP.4.2: незаполненный реквизит АОСР не останавливает проверку всего комплекта.

Причина сбоя на реальной ИД: п. 7 АОСР № 8 присутствует, но пуст; читатель создавал значение «», Plan.fact()
пропускал только None, ядро (facts.add_fact) отклоняло пустой value_raw — и останавливалась загрузка всего комплекта.
Значения в тестах условные; реальные документы не используются."""
import shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import docx  # noqa: F401
    import pdfplumber  # noqa: F401
    LIBS = True
except ImportError:
    LIBS = False

FI = {"файл": "ид.pdf", "sha256": "0" * 64}


def page(n, texts):
    return {"page": n, "method": "текстовый_слой",
            "lines": [{"text": t, "bbox": [0, i * 10, 100, i * 10 + 8], "conf": 0.99, "method": "текстовый_слой",
                       "idx": i, "page": n} for i, t in enumerate(texts)]}


def act(no, day, p7=("Засыпка траншеи",), p1=("Прокладка кабеля в трубе",), p4=("Исполнительная схема № 1",),
        p3=("Кабель АВБбШв 4х120 – сертификат соответствия № РОСС RU.АА01.Б12345, срок действия",
            "01.01.2024-31.12.2027г.")):
    """Строки АОСР по форме 344/пр: шапка, двухстрочный заголовок, пункты без пробела, подписи граф."""
    head = ["Приказ Минстроя №344/пр", "Объект капитального строительства: Ремонт здания склада",
            "Застройщик: ГБУ", "АКТ", "освидетельствования скрытых работ", f"№ {no} « {day:02d} » марта 2025 г.",
            "(дата составления акта)"]
    body = (["произвели осмотр работ, выполненных: ООО «Подрядчик»",
             "1.К освидетельствованию предъявлены следующие работы:"] + list(p1) + ["(наименование скрытых работ)",
             "2.Работы выполнены по проектной документации:", "шифр: 345-17-НВК, лист 3",
             "3.При выполнении работ применены:"] + list(p3) + ["(наименования строительных материалов)",
             "4.Предъявлены документы, подтверждающие соответствие работ предъявляемым к ним требованиям:"]
            + list(p4) + ["(исполнительные схемы и чертежи)",
             f"5.Даты: начала работ « {day:02d} » » марта 2025 г.", f"окончания работ « {day:02d} » » марта 2025 г.",
             "6.Работы выполнены в соответствии с: СП 48.13330.2019",
             "Дополнительные сведения Отсутствуют",
             "7. Разрешается производство последующих работ:"] + list(p7)
            + ["(наименование работ, строительных конструкций, участков сетей)",
               "Акт составлен в 3 экземплярах", "Приложения:", "Исполнительная схема № 1"])
    return head, body


def aosr_fields(**kw):
    from pto_reader.segment import segment
    from pto_reader.extract import aosr
    h, b = act(8, 20, **kw)
    d = segment("ид.pdf", [page(1, h), page(2, b)])
    assert [x["тип"] for x in d] == ["АОСР"], d
    return aosr(d[0], FI)


class E1_EmptyRequisites(unittest.TestCase):
    def test_empty_item7_is_not_filled_not_a_value(self):
        f = aosr_fields(p7=())
        v = f["последующие_работы"]
        self.assertIsNone(v["value"])
        self.assertTrue(v["не_заполнено"])
        self.assertIn("п. 7", v["why"])
        self.assertEqual(v["page"], 2, "место пустого пункта — страница пункта 7")

    def test_item7_of_spaces_and_underscores(self):
        for filler in (("   ",), ("________",), (" . ",)):
            f = aosr_fields(p7=filler)
            self.assertIsNone(f["последующие_работы"]["value"], filler)
            self.assertTrue(f["последующие_работы"]["не_заполнено"], filler)

    def test_filled_item7_keeps_value(self):
        f = aosr_fields()
        self.assertEqual(f["последующие_работы"]["value"], "Засыпка траншеи")
        self.assertNotIn("не_заполнено", f["последующие_работы"])

    def test_other_empty_items(self):
        f = aosr_fields(p1=(), p4=(), p3=())
        self.assertTrue(f["работы"]["не_заполнено"])
        self.assertTrue(f["приложения"]["не_заполнено"])
        self.assertEqual(f["материалы"], [])
        self.assertTrue(f["материалы_пункт"]["не_заполнено"])
        self.assertEqual(f["номер"]["value"], "8", "остальные реквизиты акта читаются")

    def test_plan_fact_skips_blank_before_evidence(self):
        from pto_reader import pipeline as PL
        d = {"файл": "ид.pdf", "страницы": [1, 1], "тип": "АОСР", "поля": {}}
        read = {"файлы": [], "документы": [], "проблемы": [], "_страницы": {}}
        with tempfile.TemporaryDirectory() as t:
            P = PL.Plan(read, t)
            for v in ({"value": "", "lines": [[1, 0]]}, {"value": "   ", "lines": [[1, 0]]},
                      {"value": "x", "raw": "  ", "lines": [[1, 0]]}):
                self.assertIsNone(P.fact(d, "АОСР № 8", "п7.работы", "наименование", v))
        self.assertEqual((P.facts, P.evidence, P.subjects, P.places), ([], {}, {}, {}),
                         "пустое значение не создаёт доказательств, субъектов и фактов")
        self.assertEqual(len([p for p in read["проблемы"] if p["вид"] == "реквизит не заполнен"]), 3)

    def test_core_still_rejects_empty_value(self):
        from pto_core.facts import add_fact
        from pto_core.util import PtoError
        with self.assertRaises(PtoError):
            add_fact(None, {"key": "k", "doc": "d", "subject": "s", "attribute": "наименование", "value_raw": ""})


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class E2_EndToEnd(unittest.TestCase):
    """Сквозной прогон: комплект из АОСР № 1–8 (DOCX), в № 8 пустой п. 7."""
    @classmethod
    def setUpClass(cls):
        import docx
        from pto_reader.pipeline import run
        cls.tmp = Path(tempfile.mkdtemp(prefix="p1mvp42_"))
        obj = cls.tmp / "объект"
        obj.mkdir()
        for n in range(1, 9):
            h, b = act(n, 2 + n, p7=() if n == 8 else ("Следующие работы",))
            dd = docx.Document()
            for t in h + b:
                dd.add_paragraph(t)
            dd.save(obj / f"АОСР_{n}.docx")
        cls.res = run(obj, cls.tmp / "результат", progress=lambda m: None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_whole_set_checked_and_empty_item_reported(self):
        r = self.res
        acts = [d for d in r["покрытие"]["документы"] if d["вид"] == "АОСР"]
        self.assertEqual(len(acts), 8)
        pr = [p for p in r["чтение"]["проблемы"] if p["вид"] == "реквизит не заполнен"]
        self.assertEqual(len(pr), 1)
        self.assertIn("АОСР № 8", pr[0]["сообщение"])
        self.assertIn("п. 7", pr[0]["сообщение"])
        order = [x for x in r["журнал_проверок"] if x["проверка"] == "XD_AOSR_ORDER"]
        self.assertEqual(len(order), 7)
        self.assertTrue(all(x["итог"] == "соответствует" for x in order))
        self.assertFalse(any("п. 7" in g["суть"] for g in r["пункты_заключения"]),
                         "пустой п. 7 не становится автоматическим замечанием")

    def test_reports_and_full_review_set(self):
        r = self.res
        for k in ("word", "excel", "markdown"):
            self.assertTrue(Path(r["отчёты"][k]).is_file(), k)
        md = Path(r["отчёты"]["markdown"]).read_text(encoding="utf-8")
        self.assertIn("Состояние проверки", md)
        self.assertIn("АОСР № 8", md)
        self.assertIn("автоматическим нарушением не считается", md)
        rv = r["рецензирование"]
        self.assertTrue(rv["готово"])
        self.assertEqual(len(rv["файлы"]), 8)


if __name__ == "__main__":
    unittest.main()
