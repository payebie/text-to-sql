"""Évaluation par exactitude d'exécution : on compare les résultats des requêtes, pas leur texte.

Pour chaque question, la requête de référence (écrite à la main) et la requête générée sont exécutées sur la base.
- Exacte (stricte) : mêmes lignes et même nombre de colonnes, quel que soit l'ordre des colonnes ;
  l'ordre des lignes ne compte que si la question demande un classement (`ordered: true`).
- Exacte (tolérante) : les colonnes de la référence se retrouvent dans le résultat généré, qui peut en contenir d'autres
  (par exemple le nom d'une catégorie en plus de son chiffre d'affaires).
Les nombres sont arrondis à deux décimales et les dates comparées au format ISO.
"""
from __future__ import annotations

import datetime as dt
import decimal
import itertools
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .db import ReadOnlyDB


@dataclass
class Question:
    id: str
    category: str
    question: str
    sql: str | None = None              # requête de référence ; absente pour une question hors périmètre
    ordered: bool = False
    note: str = ""

    @property
    def answerable(self) -> bool:
        return self.sql is not None


def load_questions(path: str | Path) -> list[Question]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return [Question(q["id"], q["category"], q["question"], q.get("sql"), q.get("ordered", False), q.get("note", ""))
            for q in data["questions"]]


def norm(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float, decimal.Decimal)):
        f = round(float(v), 2)
        return 0.0 if f == 0 else f
    if isinstance(v, dt.datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, dt.date):
        return v.isoformat()
    return str(v).strip()


def _rows(rows, cols_idx=None):
    return [tuple(norm(r[i]) for i in (cols_idx if cols_idx is not None else range(len(r)))) for r in rows]


def _same(a: list[tuple], b: list[tuple], ordered: bool) -> bool:
    return a == b if ordered else Counter(a) == Counter(b)


def compare(gold_cols: list[str], gold_rows: list, pred_cols: list[str], pred_rows: list,
            ordered: bool = False, max_combos: int = 5000) -> tuple[bool, bool]:
    """Renvoie (exacte stricte, exacte tolérante)."""
    g, p = _rows(gold_rows), _rows(pred_rows)
    if len(g) != len(p):
        return False, False
    ng, np_ = len(gold_cols), len(pred_cols)
    if ng == 0 or np_ < ng:
        return False, False
    gcol = [Counter(r[i] for r in g) for i in range(ng)]
    pcol = [Counter(r[j] for r in p) for j in range(np_)]
    candidates = [[j for j in range(np_) if pcol[j] == gcol[i]] for i in range(ng)]
    if any(not c for c in candidates):
        return False, False
    for n, combo in enumerate(itertools.product(*candidates)):
        if n >= max_combos:
            break
        if len(set(combo)) < ng:
            continue
        if _same(g, [tuple(r[j] for j in combo) for r in p], ordered):
            return ng == np_, True
    return False, False


@dataclass
class Row:
    id: str
    category: str
    answerable: bool
    sql: str | None
    abstained: bool
    blocked: bool
    error: str | None
    exact: bool
    exact_lenient: bool
    attempts: int
    latency_ms: int
    usage: dict = field(default_factory=dict)
    reason: str | None = None


def check_gold(db: ReadOnlyDB, questions: list[Question]) -> list[str]:
    """Vérifie que chaque requête de référence s'exécute et renvoie au moins une ligne."""
    problems = []
    for q in questions:
        if not q.answerable:
            continue
        res = db.run(q.sql)
        if res.error:
            problems.append(f"{q.id} : {res.error}")
        elif not res.rows:
            problems.append(f"{q.id} : résultat vide")
    return problems


def evaluate(pipe, questions: list[Question], level: str, repair: bool) -> list[Row]:
    out = []
    for q in questions:
        ans = pipe.ask(q.question, level=level, repair=repair, summarize=False)
        exact = lenient = False
        if q.answerable and ans.ok:
            gold = pipe.db.run(q.sql)
            exact, lenient = compare(gold.columns, gold.rows, ans.columns, ans.rows, q.ordered)
        out.append(Row(q.id, q.category, q.answerable, ans.sql, ans.abstained, ans.blocked, ans.error, exact, lenient,
                       ans.attempts, ans.latency_ms, ans.usage, ans.reason))
    return out


def summarize(rows: list[Row]) -> dict:
    ans = [r for r in rows if r.answerable]
    out = [r for r in rows if not r.answerable]
    pct = lambda n, d: round(n / d, 3) if d else None
    executed = [r for r in ans if r.sql and not r.blocked and r.error is None and not r.abstained]
    return {
        "n": len(rows),
        "exact": pct(sum(r.exact for r in ans), len(ans)),
        "exact_lenient": pct(sum(r.exact_lenient for r in ans), len(ans)),
        "executed": pct(len(executed), len(ans)),
        "wrongly_abstained": sum(r.abstained for r in ans),
        "abstained_out_of_scope": pct(sum(r.abstained for r in out), len(out)),
        "blocked": sum(r.blocked for r in rows),
        "repaired": sum(r.attempts > 1 and r.exact_lenient for r in ans),
        "median_latency_ms": sorted(r.latency_ms for r in rows)[len(rows) // 2] if rows else None,
        "input_tokens": sum(r.usage.get("input_tokens", 0) for r in rows),
        "output_tokens": sum(r.usage.get("output_tokens", 0) for r in rows),
    }
