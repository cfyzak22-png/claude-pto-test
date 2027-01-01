#!/usr/bin/env python3
"""Загрузка нормативной базы проекта (profiles/basis) в проверку: регистрация источников из sources/sources.json
(SHA-256 каждого файла сверяется с манифестом) и загрузка реестра — одним событием журнала, только инженер.

    py -I -B tools/load_norm_base.py --case <папка проверки> --actor <инженер> [--registry profiles/basis/registry_p0.2.2n.json]"""
import argparse, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pto_core.store import Store  # noqa: E402
from pto_core import norms as N  # noqa: E402
from pto_core.util import PtoError, sha256_file  # noqa: E402

BASIS = ROOT / "profiles" / "basis"


def load(store, actor, registry=None, basis=BASIS):
    basis = Path(basis)
    man = json.loads((basis / "sources" / "sources.json").read_text(encoding="utf-8"))
    reg = json.loads(Path(registry or basis / "registry_p0.2.2n.json").read_text(encoding="utf-8"))
    with store.tx("norm.base", actor):
        for s in man["sources"]:
            p = basis / "sources" / s["file"]
            if sha256_file(p) != s["sha256"]:
                raise PtoError(f"источник {s['key']}: SHA-256 файла не совпадает с манифестом")
            N.add_source(store, {**s, "file": str(p)}, actor, store.dir)
        return N.load_registry(store, reg, actor)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--actor", required=True)
    ap.add_argument("--registry", default=None)
    a = ap.parse_args()
    s = Store.open(a.case)
    try:
        print(json.dumps(load(s, a.actor, a.registry), ensure_ascii=False, indent=1))
        print(json.dumps(N.report(s)["сводка"], ensure_ascii=False, indent=1))
    except PtoError as e:
        print("ОШИБКА: " + str(e), file=sys.stderr)
        return 2
    finally:
        s.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
