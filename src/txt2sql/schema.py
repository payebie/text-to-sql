"""Description du schéma donnée au modèle, à trois niveaux de détail (mesurés séparément) :

- « schema »      : tables, colonnes et types, tels que DuckDB les connaît ;
- « dictionnaire » : + description de chaque table et colonne, relations, définitions métier ;
- « valeurs »     : + valeurs possibles des colonnes catégorielles (statuts, moyens de paiement…).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .db import TABLES, ReadOnlyDB

DICTIONARY = Path(__file__).with_name("dictionary.yaml")
LEVELS = ("schema", "dictionnaire", "valeurs")
MAX_DISTINCT = 12          # une colonne texte avec au plus autant de valeurs distinctes est jugée catégorielle


@dataclass
class Column:
    name: str
    type: str
    description: str = ""
    values: list[str] = field(default_factory=list)


@dataclass
class Table:
    name: str
    rows: int
    description: str = ""
    columns: list[Column] = field(default_factory=list)


@dataclass
class Schema:
    tables: list[Table]
    relations: list[str]
    definitions: list[str]

    def render(self, level: str = "valeurs") -> str:
        if level not in LEVELS:
            raise ValueError(f"niveau inconnu : {level} (attendu : {', '.join(LEVELS)})")
        rich = level != "schema"
        out = []
        for t in self.tables:
            head = f"Table {t.name} ({t.rows:,} lignes)".replace(",", " ")
            out.append(f"{head} : {t.description}" if rich and t.description else head)
            for c in t.columns:
                line = f"  - {c.name} {c.type}"
                if rich and c.description:
                    line += f" : {c.description}"
                if level == "valeurs" and c.values:
                    line += f" Valeurs : {', '.join(c.values)}."
                out.append(line)
            out.append("")
        if rich:
            out.append("Relations (clés de jointure) :")
            out += [f"  - {r}" for r in self.relations]
            out.append("")
            out.append("Définitions métier à respecter :")
            out += [f"  - {d}" for d in self.definitions]
        return "\n".join(out).strip()

    def column_names(self) -> dict[str, set[str]]:
        return {t.name: {c.name for c in t.columns} for t in self.tables}


def load_dictionary(path: Path = DICTIONARY) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def introspect(db: ReadOnlyDB, dictionary: dict | None = None) -> Schema:
    d = dictionary or load_dictionary()
    tables = []
    for name in TABLES:
        info = d["tables"].get(name, {})
        cols_desc = info.get("columns", {})
        rows = db.run(f"SELECT count(*) FROM {name}").rows[0][0]
        cols = []
        for col, typ in db.run(
            "SELECT column_name, data_type FROM information_schema.columns "
            f"WHERE table_name = '{name}' ORDER BY ordinal_position"
        ).rows:
            values = []
            if typ == "VARCHAR":
                res = db.run(f'SELECT DISTINCT "{col}" FROM {name} WHERE "{col}" IS NOT NULL ORDER BY 1 LIMIT {MAX_DISTINCT + 1}')
                if len(res.rows) <= MAX_DISTINCT and not col.endswith("_id"):
                    values = [r[0] for r in res.rows]
            cols.append(Column(col, typ, cols_desc.get(col, ""), values))
        tables.append(Table(name, rows, info.get("description", ""), cols))
    return Schema(tables, d.get("relations", []), d.get("definitions", []))
