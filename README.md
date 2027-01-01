# PTO Document Audit / ПТО — контроль исполнительной документации

An experimental open-source toolkit for construction documentation QA. It helps site engineers and technical office engineers extract facts, track source evidence, compare document registers, and prepare traceable review reports for Russian-language construction records.

This initial public snapshot is based on the privately developed Claude ПТО 1.4 P1-MVP.4.2 (2026-11-07) and the ПТО-МКД norm-control V2.1 workflow (2026-11-14). It is not affiliated with OpenAI or Anthropic. No deployment, download, or external-user count is claimed.

## What is included

- `pto_core/` — Python 3.12+ command-line core: facts, evidence, work roles, cross-checks, rules, coverage, provenance, immutable audit log and reports.
- `pto_reader/` — document-reading pipeline for PDF/DOCX/XLSX, extraction and review reports.
- `tools/` — CLI entry points and development utilities.
- `tests/` — regression tests and explicitly synthetic example documents. Some legacy tests still require private reference inputs; those inputs are not included.
- `profiles/` — preliminary requirements profile and text-check exceptions; not a legal determination.
- `mkd/` — reusable capital-repair workflow instructions, checklists, and blank DOCX/XLSX templates.

## Quick start

```sh
python pto-core.py --help
python -m venv .venv
# Activate the virtual environment before installing dependencies.
python -m pip install -r requirements_p1.txt
python tools/p1_read.py --help
python -m unittest discover -s tests -p test_p1_mvp42.py -q
```

The original dependency pins and Windows setup scripts are preserved. Dependency availability and full cross-platform compatibility have not yet been validated. Some legacy norm-source, OCR, and pilot workflows require locally supplied reference materials; no copies of real project documents, pilot exports, or third-party norm PDFs are distributed.

## Safety and scope

Experimental QA assistance only: findings and normative applicability must be verified by a qualified engineer for the specific object. Not a substitute for professional engineering review, regulatory compliance assessment or signed acceptance documentation. Do not upload client documents or credentials to public issues. Use synthetic reproductions.

## Русский

Инструмент помогает проверять исполнительную документацию: извлекает реквизиты и факты, связывает их с доказательствами, сопоставляет документы, формирует прослеживаемые замечания. В комплекте также шаблоны для ПТО-МКД. Проект находится на стадии MVP: нормативная применимость и результаты всегда проверяются инженером. Реальные документы объектов и промежуточные диагностические результаты исключены из публичной версии.

License: MIT, covering the original software and associated original documentation. Dependencies and external material retain their respective terms.
