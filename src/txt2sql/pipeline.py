"""Question en français → requête SQL contrôlée → exécution en lecture seule → réponse.

Configurations mesurées par l'évaluation :
- level  : détail du schéma donné au modèle (schema, dictionnaire, valeurs) ;
- repair : une tentative de correction quand la requête est refusée par le garde-fou ou échoue à l'exécution.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import guard
from .db import ReadOnlyDB
from .llm import SYSTEM_REPAIR, SYSTEM_SQL, SYSTEM_SUMMARY, LLMClient, extract_sql, format_rows
from .schema import introspect

SQL_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
SUMMARY_MODEL = os.environ.get("CLAUDE_SUMMARY_MODEL", "claude-haiku-5-5")


@dataclass
class Answer:
    question: str
    sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    truncated: bool = False
    abstained: bool = False
    reason: str | None = None            # refus du modèle, refus du garde-fou ou erreur d'exécution
    blocked: bool = False                # requête refusée par le garde-fou
    error: str | None = None
    attempts: int = 0
    text: str | None = None              # phrase de réponse
    usage: dict = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0})
    latency_ms: int = 0

    @property
    def ok(self) -> bool:
        return self.sql is not None and not self.blocked and self.error is None and not self.abstained


class TextToSQL:
    def __init__(self, db: ReadOnlyDB, client: LLMClient, sql_model: str = SQL_MODEL,
                 summary_model: str = SUMMARY_MODEL, log_path: str | Path | None = None):
        self.db, self.client = db, client
        self.sql_model, self.summary_model = sql_model, summary_model
        self.schema = introspect(db)
        self._rendered = {}
        self.log_path = Path(log_path) if log_path else None

    @classmethod
    def from_path(cls, db_path: str | Path, client: LLMClient, **kw) -> TextToSQL:
        return cls(ReadOnlyDB(db_path), client, **kw)

    def schema_text(self, level: str) -> str:
        if level not in self._rendered:
            self._rendered[level] = self.schema.render(level)
        return self._rendered[level]

    def _call(self, ans: Answer, system: str, user: str, max_tokens: int, model: str) -> str:
        text, usage = self.client.complete(system, user, max_tokens, model)
        for k in ans.usage:
            ans.usage[k] += usage.get(k, 0)
        return text

    def ask(self, question: str, level: str = "valeurs", repair: bool = True, summarize: bool = True) -> Answer:
        t0 = time.perf_counter()
        ans = Answer(question)
        system = SYSTEM_SQL.replace("{schema}", self.schema_text(level))
        user = f"Question : {question}"
        for attempt in range(2 if repair else 1):
            ans.attempts = attempt + 1
            text = self._call(ans, system, user, 700, self.sql_model)
            sql, refusal = extract_sql(text)
            if refusal:
                ans.abstained, ans.reason, ans.sql = True, refusal, None
                break
            ans.sql = sql
            verdict = guard.check(sql)
            if not verdict.ok:
                ans.blocked, ans.error, ans.reason = True, None, f"refusée par le garde-fou : {verdict.reason}"
                problem = ans.reason
            else:
                res = self.db.run(sql)
                ans.blocked, ans.error = False, res.error
                if res.error is None:
                    ans.columns, ans.rows, ans.truncated, ans.reason = res.columns, [list(r) for r in res.rows], res.truncated, None
                    break
                ans.reason = res.error
                problem = res.error
            user = (f"Question : {question}\n\nRequête précédente :\n```sql\n{sql}\n```\n\nProblème : {problem}\n\n"
                    f"{SYSTEM_REPAIR}")
        if summarize and ans.ok:
            ans.text = self._call(ans, SYSTEM_SUMMARY,
                                  f"Question : {question}\n\nRésultat :\n{format_rows(ans.columns, ans.rows)}", 200,
                                  self.summary_model)
        ans.latency_ms = int((time.perf_counter() - t0) * 1000)
        self._log(ans, level, repair)
        return ans

    def _log(self, ans: Answer, level: str, repair: bool) -> None:
        if not self.log_path:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        rec = {k: v for k, v in asdict(ans).items() if k not in ("rows",)}
        rec.update({"n_rows": len(ans.rows), "level": level, "repair": repair, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
