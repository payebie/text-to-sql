"""Garde-fou appliqué à toute requête générée, avant exécution.

Une requête n'est exécutée que si elle est une seule instruction de lecture (SELECT, WITH, UNION…),
n'utilise que les tables de la base et n'appelle aucune fonction capable de lire un fichier ou le système.
La connexion DuckDB en lecture seule (`db.ReadOnlyDB`) reste une seconde barrière si ce contrôle laissait passer quelque chose.
"""
from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from .db import TABLES

READ_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)
FORBIDDEN_NODES = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter, exp.Command,
                   exp.Pragma, exp.Set, exp.Copy, exp.Attach, exp.Detach, exp.Use, exp.TruncateTable, exp.Transaction)
FORBIDDEN_FUNCTIONS = {
    "read_csv", "read_csv_auto", "read_parquet", "read_json", "read_json_auto", "read_text", "read_blob",
    "parquet_scan", "csv_scan", "glob", "getenv", "current_setting", "duckdb_settings", "duckdb_secrets",
    "duckdb_extensions", "query", "query_table", "sniff_csv", "read_xlsx", "load_extension",
}


@dataclass
class Verdict:
    ok: bool
    reason: str = ""
    tables: tuple[str, ...] = ()


def check(sql: str, allowed_tables: set[str] | None = None) -> Verdict:
    allowed = {t.lower() for t in (allowed_tables or set(TABLES))}
    sql = (sql or "").strip().rstrip(";").strip()
    if not sql:
        return Verdict(False, "requête vide")
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except ParseError as e:
        return Verdict(False, f"requête illisible : {str(e).splitlines()[0][:200]}")
    if len(statements) != 1:
        return Verdict(False, "une seule instruction est autorisée")
    tree = statements[0]
    if not isinstance(tree, READ_ROOTS):
        return Verdict(False, f"seules les requêtes de lecture sont autorisées (reçu : {type(tree).__name__})")
    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            return Verdict(False, f"instruction interdite : {type(node).__name__}")
        if isinstance(node, (exp.Anonymous, exp.Func)):
            name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()
            if name in FORBIDDEN_FUNCTIONS:
                return Verdict(False, f"fonction interdite : {name}")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    used = []
    for t in tree.find_all(exp.Table):
        if not isinstance(t.this, exp.Identifier):          # fonction de table, ex. read_csv('…')
            return Verdict(False, f"source de données interdite : {t.this.sql(dialect='duckdb')[:80]}")
        if t.db or t.catalog:
            return Verdict(False, f"schéma ou base non autorisé : {t.sql(dialect='duckdb')}")
        name = t.name.lower()
        if name in ctes:
            continue
        if name not in allowed:
            return Verdict(False, f"table inconnue : {t.name}")
        used.append(name)
    return Verdict(True, tables=tuple(sorted(set(used))))
