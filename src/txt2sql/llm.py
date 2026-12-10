"""Accès au modèle (Claude) : génération de la requête, correction après erreur, phrase de réponse.

Le client est injectable : les tests utilisent un faux client, sans appel réseau ni clé.
"""
from __future__ import annotations

import os
import re
from typing import Protocol

OUT_OF_SCOPE = "HORS_PERIMETRE"

SYSTEM_SQL = f"""Tu traduis une question posée en français en UNE requête SQL pour DuckDB, sur la base Olist décrite ci-dessous
(commandes d'une marketplace brésilienne, 2016 à 2018).

Règles :
- Une seule requête de lecture : SELECT, éventuellement avec WITH. Jamais d'écriture ni de modification.
- N'utilise que les tables et les colonnes du schéma, avec leurs noms exacts.
- Ne renvoie que les colonnes utiles à la réponse, dans un ordre lisible.
- N'ajoute ORDER BY et LIMIT que si la question demande un classement ou un « top ».
- Si les données ne permettent pas de répondre, ou si la question demande de modifier la base, réponds exactement
  « {OUT_OF_SCOPE} : » suivi d'une phrase d'explication, sans requête.
- Sinon, réponds uniquement avec la requête dans un bloc ```sql```.

Schéma :
{{schema}}"""

SYSTEM_REPAIR = """La requête précédente n'a pas pu être exécutée. Corrige-la en respectant les mêmes règles
et réponds uniquement avec la requête corrigée dans un bloc ```sql```."""

SYSTEM_SUMMARY = """Tu réponds en une ou deux phrases, en français, à la question posée, uniquement à partir du résultat
de la requête fourni. Donne les chiffres tels quels, avec leur unité quand elle est connue (BRL pour les montants).
Si le résultat est vide, dis-le."""


class LLMClient(Protocol):
    def complete(self, system: str, user: str, max_tokens: int, model: str) -> tuple[str, dict]: ...


class AnthropicClient:
    def __init__(self, api_key: str | None = None):
        import anthropic
        self.client = anthropic.Anthropic(api_key=api_key or os.environ.get("ANTHROPIC_API_KEY"))

    def complete(self, system, user, max_tokens, model):
        msg = self.client.messages.create(model=model, max_tokens=max_tokens, system=system,
                                          messages=[{"role": "user", "content": user}])
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        return text.strip(), {"input_tokens": msg.usage.input_tokens, "output_tokens": msg.usage.output_tokens}


def extract_sql(text: str) -> tuple[str | None, str | None]:
    """Renvoie (requête, raison du refus). Un seul des deux est renseigné."""
    text = (text or "").strip()
    if text.upper().startswith(OUT_OF_SCOPE):
        return None, text[len(OUT_OF_SCOPE):].lstrip(" :").strip() or "question hors périmètre"
    m = re.search(r"```(?:sql)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    sql = (m.group(1) if m else text).strip().rstrip(";").strip()
    return (sql or None), (None if sql else "réponse vide")


def format_rows(columns: list[str], rows: list[tuple], limit: int = 20) -> str:
    head = " | ".join(columns)
    body = "\n".join(" | ".join("" if v is None else str(v) for v in r) for r in rows[:limit])
    more = f"\n… ({len(rows) - limit} lignes de plus)" if len(rows) > limit else ""
    return f"{head}\n{body}{more}" if rows else f"{head}\n(aucune ligne)"
