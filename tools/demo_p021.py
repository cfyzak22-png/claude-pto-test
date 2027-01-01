#!/usr/bin/env python3
"""Демонстрация P0.2.1 на синтетическом контрольном комплекте (не на реальной ИД):
  А) комплект P0.1 с явными запусками читателей (tests/p01_adapter.py) — оценка по эталону и стабильность ID
     относительно выгрузки P0.1-final;
  Б) тот же комплект БЕЗ запусков читателей — сколько фактов выше F1 и замечаний в разделе 1 (ожидается 0).

    python -I -B tools/demo_p021.py --p01 test_results/p0.1-final/demo/export.json --out test_results/p0.2.1/demo"""
import argparse, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import helpers as H  # noqa: E402
from helpers import CC  # noqa: E402
from pto_core import scoring as S, provenance as P  # noqa: E402
from pto_core.util import write_json  # noqa: E402


def run(adapt):
    c = H.Case()
    try:
        c.intake()
        c.load(CC.build(), adapt=adapt)
        c.cross()
        c.rules()
        c.agents()
        c.load(CC.SECOND_READING, adapt=adapt)
        c.cross()
        data = c.export()
        levels = {f"F{r['F']}": r["n"] for r in c.s.q("SELECT F, COUNT(*) n FROM fact GROUP BY F ORDER BY F")}
        sources = {r["s"]: r["n"] for r in c.s.q("SELECT CASE WHEN source LIKE 'reader:%' THEN 'reader' ELSE source END s, "
                                                  "COUNT(*) n FROM evidence GROUP BY s ORDER BY s")}
        return data, levels, sources, c.s.verify_log()["целостность_подтверждена"], P.verify(c.s)
    finally:
        c.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--p01", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    gold = json.loads((ROOT / "tests" / "data" / "gold_synthetic.json").read_text(encoding="utf-8"))
    data, levels, sources, log_ok, prov = run(True)
    write_json(out / "export.json", data)
    score = S.score(data, gold)
    ids = S.id_stability(json.loads((ROOT / a.p01).read_text(encoding="utf-8")), data)
    data_b, levels_b, sources_b, log_b, _ = run(False)
    res = {"А_с_запусками_читателей": {"уровни_фактов": levels, "источники_доказательств": sources,
                                       "оценка": score["сводка"], "стабильность_ID_относительно_P0.1": ids,
                                       "журнал_цел": log_ok, "происхождение_подтверждено": prov["происхождение_подтверждено"],
                                       "запусков": prov["запусков"]},
           "Б_без_запусков_читателей": {"уровни_фактов": levels_b, "источники_доказательств": sources_b,
                                        "в_разделе_1": [i["ID"] for i in data_b["замечания"] if i["раздел_02"] == 1],
                                        "оценка": S.score(data_b, gold)["сводка"], "журнал_цел": log_b}}
    write_json(out / "demo_summary.json", res)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
