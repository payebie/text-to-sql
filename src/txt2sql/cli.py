"""Interface en ligne de commande.

  load       construit la base DuckDB à partir du zip Kaggle (ou d'un dossier de CSV)
  schema     affiche le schéma tel qu'il est donné au modèle
  sql        exécute une requête à la main, après le garde-fou
  ask        pose une question en français (nécessite ANTHROPIC_API_KEY)
  check-gold vérifie que les requêtes de référence s'exécutent (sans clé)
  eval       mesure l'exactitude d'exécution selon la configuration (nécessite ANTHROPIC_API_KEY)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from . import guard
from .db import ReadOnlyDB, build_database
from .evaluate import check_gold, evaluate, load_questions, summarize
from .llm import format_rows

DB = Path(os.environ.get("TXT2SQL_DB", "data/olist.duckdb"))
RESULTS = Path("eval/results")
CONFIGS = {  # nom : (niveau de schéma, correction après erreur)
    "schema": ("schema", False),
    "dictionnaire": ("dictionnaire", False),
    "valeurs": ("valeurs", False),
    "valeurs+correction": ("valeurs", True),
}


def _db() -> ReadOnlyDB:
    if not DB.exists():
        sys.exit(f"Base absente : {DB}. Lancez d'abord : python -m txt2sql load <zip Kaggle ou dossier de CSV>")
    return ReadOnlyDB(DB)


def _client():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Clé absente : définissez ANTHROPIC_API_KEY dans ce terminal (voir le README).")
    from .llm import AnthropicClient
    return AnthropicClient()


def _pipe():
    from .pipeline import TextToSQL
    client = _client()
    return TextToSQL(_db(), client, log_path="logs/questions.jsonl")


def cmd_load(a):
    counts = build_database(a.source, DB)
    for t, n in counts.items():
        print(f"{t:22} {n:>10,}".replace(",", " "))
    print(f"Base créée : {DB}")


def cmd_schema(a):
    from .schema import introspect
    print(introspect(_db()).render(a.level))


def cmd_sql(a):
    v = guard.check(a.sql)
    if not v.ok:
        sys.exit(f"Refusée : {v.reason}")
    res = _db().run(a.sql)
    print(res.error or format_rows(res.columns, [list(r) for r in res.rows], limit=50))


def cmd_ask(a):
    level, repair = CONFIGS[a.config]
    ans = _pipe().ask(a.question, level=level, repair=repair)
    if ans.abstained:
        print(f"Hors périmètre : {ans.reason}")
        return
    print(f"SQL :\n{ans.sql}\n")
    if not ans.ok:
        print(f"Échec : {ans.reason}")
        return
    print(format_rows(ans.columns, ans.rows))
    if ans.text:
        print(f"\n{ans.text}")


def cmd_check_gold(a):
    questions = load_questions(a.questions)
    problems = check_gold(_db(), questions)
    n = sum(q.answerable for q in questions)
    print(f"{n - len(problems)} / {n} requêtes de référence valides")
    for p in problems:
        print("  -", p)
    if problems:
        sys.exit(1)


def _table(rows: list[dict], cols: list[str]) -> str:
    head = "| " + " | ".join(cols) + " |\n|" + "---|" * len(cols) + "\n"
    return head + "".join("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |\n" for r in rows)


def cmd_eval(a):
    questions = load_questions(a.questions)
    pipe = _pipe()
    tag = Path(a.questions).stem
    names = a.configs.split(",") if a.configs else list(CONFIGS)
    RESULTS.mkdir(parents=True, exist_ok=True)
    table, detail = [], {}
    for name in names:
        level, repair = CONFIGS[name]
        print(f"→ configuration {name}…", file=sys.stderr)
        rows = evaluate(pipe, questions, level, repair)
        s = summarize(rows)
        table.append({"Configuration": name, **s})
        detail[name] = {"summary": s, "rows": [asdict(r) for r in rows]}
    (RESULTS / f"eval-{tag}.json").write_text(json.dumps(detail, ensure_ascii=False, indent=1, default=str),
                                              encoding="utf-8")
    cols = ["Configuration", "exact", "exact_lenient", "executed", "wrongly_abstained", "abstained_out_of_scope",
            "blocked", "repaired", "median_latency_ms", "input_tokens", "output_tokens"]
    md = _table(table, cols)
    (RESULTS / f"eval-{tag}.md").write_text(md, encoding="utf-8")
    print(md)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(prog="txt2sql", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(required=True)
    s = sub.add_parser("load", help="construit la base DuckDB")
    s.add_argument("source", help="zip Kaggle ou dossier contenant les CSV Olist"); s.set_defaults(fn=cmd_load)
    s = sub.add_parser("schema", help="affiche le schéma donné au modèle")
    s.add_argument("--level", default="valeurs", choices=["schema", "dictionnaire", "valeurs"]); s.set_defaults(fn=cmd_schema)
    s = sub.add_parser("sql", help="exécute une requête après le garde-fou")
    s.add_argument("sql"); s.set_defaults(fn=cmd_sql)
    s = sub.add_parser("ask", help="pose une question en français")
    s.add_argument("question"); s.add_argument("--config", default="valeurs+correction", choices=list(CONFIGS))
    s.set_defaults(fn=cmd_ask)
    s = sub.add_parser("check-gold", help="vérifie les requêtes de référence")
    s.add_argument("--questions", default="eval/questions.yaml"); s.set_defaults(fn=cmd_check_gold)
    s = sub.add_parser("eval", help="évalue l'exactitude d'exécution")
    s.add_argument("--questions", default="eval/questions.yaml")
    s.add_argument("--configs", help=f"configurations séparées par des virgules parmi : {', '.join(CONFIGS)}")
    s.set_defaults(fn=cmd_eval)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
