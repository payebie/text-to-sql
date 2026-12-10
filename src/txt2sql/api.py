"""API HTTP de démonstration : POST /ask, GET /schema, GET /health."""
from __future__ import annotations

import os
from functools import lru_cache

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .pipeline import TextToSQL

app = FastAPI(title="Texte vers SQL sur Olist", version="0.1.0")


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    level: str = "valeurs"
    repair: bool = True


@lru_cache(maxsize=1)
def get_pipeline() -> TextToSQL:
    from .llm import AnthropicClient
    return TextToSQL.from_path(os.environ.get("TXT2SQL_DB", "data/olist.duckdb"), AnthropicClient(),
                               log_path="logs/questions.jsonl")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/schema")
def schema(level: str = "valeurs"):
    return {"level": level, "schema": get_pipeline().schema_text(level)}


@app.post("/ask")
def ask(body: AskIn):
    if body.level not in ("schema", "dictionnaire", "valeurs"):
        raise HTTPException(422, "level doit valoir schema, dictionnaire ou valeurs")
    a = get_pipeline().ask(body.question, level=body.level, repair=body.repair)
    return {"question": a.question, "sql": a.sql, "columns": a.columns, "rows": a.rows[:200], "truncated": a.truncated,
            "answer": a.text, "abstained": a.abstained, "blocked": a.blocked, "reason": a.reason,
            "attempts": a.attempts, "latency_ms": a.latency_ms}
