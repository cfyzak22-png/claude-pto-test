"""Вспомогательные функции тестов: временные папки объекта и проверки, полный прогон контрольного комплекта."""
import copy, hashlib, itertools, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from pto_core.store import Store  # noqa: E402
from pto_core import intake as I, manifest as M, crosscheck as X, rules as R, findings as FI, export as E  # noqa: E402
import control_case as CC  # noqa: E402
import p01_adapter as AD  # noqa: E402
from pto_core import roles as RL, provenance as P, facts as F  # noqa: E402

PREFIX = "PTO-TEST"
ENGINEER = "инженер"
# P0.2.1: явные роли участников тестовых сценариев P0.1 (имена — как в тестах P0.1)
TEST_ROLES = (("инженер ПТО", "engineer"), ("критик", "critic"), ("критик2", "critic"), ("агент", "agent"),
              ("читатель", "reader"))


_seq = itertools.count(1)


def _bind(s, m):
    """Внутри транзакции: синтетический манифест P0.1 -> зарегистрированные запуски читателей (p01_adapter)."""
    a = AD.adapt(m, s, I.object_root(s), s.dir / "_синт_вывод", f"T{next(_seq)}")
    for r in a.get("reader_runs", []):
        P.register_run(s, r, AD.READER, s.dir)
    return a


def add_block(s, b):
    """P0.2.1: текстовый блок через зарегистрированный запуск; отметка ВИДИМОСТЬ_ПРОВЕРЕНА — подтверждение
    независимым запуском OCR (как в p01_adapter). Вызывать внутри транзакции."""
    a = _bind(s, {"text_blocks": [b]})
    tid = F.add_text_block(s, a["text_blocks"][0])
    for c in a.get("confirmations", []):
        P.confirm(s, c, AD.READER)
    return tid


def add_ev(s, e):
    """P0.2.1: доказательство без текстового блока — блок вывода зарегистрированного запуска своего метода."""
    return F.add_evidence(s, _bind(s, {"evidence": [e]})["evidence"][0], s.dir)


def tree_sha(root):
    out = {}
    for dp, dn, fn in os.walk(root):
        for f in fn:
            p = Path(dp) / f
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class Case:
    def __init__(self, files=None):
        self.tmp = Path(tempfile.mkdtemp(prefix="pto14_"))
        self.obj = self.tmp / "объект"
        self.case = self.tmp / "проверка"
        self.out = self.tmp / "выход"
        CC.write_files(self.obj, files or CC.FILES)
        self.s = Store.create(self.case, {"object_root": str(self.obj.resolve()), "prefix": PREFIX, "name": "тест"},
                              engineer=ENGINEER, roles=[(w, r) for w, r in TEST_ROLES])
        self._loads = 0

    def close(self):
        self.s.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def intake(self):
        return I.intake(self.s)

    def load(self, m, adapt=True):
        """adapt=True — синтетический манифест P0.1 выражается явными запусками читателей (p01_adapter)."""
        self._loads += 1
        if adapt:
            m = AD.adapt(m, self.s, self.obj, self.tmp / "читатели", f"L{self._loads}")
        return M.load(self.s, copy.deepcopy(m), actor=ENGINEER, case_dir=self.case)

    def cross(self):
        rid, props, summ = X.run(self.s)
        return FI.process(self.s, rid, props, X.scope_for(self.s, X.RULES))

    def rules(self, exceptions=None):
        rid, props, summ = R.run(self.s, exceptions_path=exceptions)
        return FI.process(self.s, rid, props, X.scope_for(self.s, R.RULE_CODES))

    def agents(self, items=None):
        return FI.submit_agent_proposals(self.s, copy.deepcopy(items if items is not None else CC.AGENT_PROPOSALS), "агент")

    def export(self):
        return E.build(self.s)

    def full(self, second_reading=False):
        self.intake()
        self.load(CC.build())
        if second_reading:
            self.load(CC.SECOND_READING)
        self.cross()
        self.rules()
        self.agents()
        return self.export()

    def issues(self, **where):
        rows = self.s.q("SELECT * FROM issue ORDER BY id")
        out = []
        for r in rows:
            a = json.loads(r["anchor_json"])
            ok = True
            for k, v in where.items():
                if k == "lineage":
                    ok = ok and v in a["lineages"]
                elif k in a:
                    ok = ok and a[k] == v
                else:
                    ok = ok and r.get(k) == v
            if ok:
                out.append(r)
        return out


def cli(*args):
    r = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "pto-core.py"), *map(str, args)],
                       capture_output=True, encoding="utf-8", errors="replace",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    return r.returncode, r.stdout, r.stderr
