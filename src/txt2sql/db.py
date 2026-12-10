"""Chargement des fichiers Olist dans une base DuckDB, puis ouverture en lecture seule.

La base est construite une fois à partir du zip publié sur Kaggle (ou d'un dossier de CSV).
Les requêtes générées s'exécutent ensuite sur une connexion en lecture seule, sans accès aux fichiers
ni au réseau, avec une configuration verrouillée : c'est la seconde barrière après `guard.py`.
"""
from __future__ import annotations

import shutil
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

# nom de la table dans la base : fichier CSV d'origine
TABLES = {
    "orders": "olist_orders_dataset.csv",
    "order_items": "olist_order_items_dataset.csv",
    "payments": "olist_order_payments_dataset.csv",
    "reviews": "olist_order_reviews_dataset.csv",
    "customers": "olist_customers_dataset.csv",
    "sellers": "olist_sellers_dataset.csv",
    "products": "olist_products_dataset.csv",
    "category_translation": "product_category_name_translation.csv",
    "geolocation": "olist_geolocation_dataset.csv",
}

MAX_ROWS = 10_000          # lignes lues au plus pour une requête générée
TIMEOUT_S = 20.0           # au-delà, la requête est interrompue


def _find_csvs(root: Path) -> dict[str, Path]:
    found = {p.name: p for p in root.rglob("*.csv")}
    missing = [f for f in TABLES.values() if f not in found]
    if missing:
        raise FileNotFoundError(f"Fichiers absents : {', '.join(missing)}")
    return {table: found[name] for table, name in TABLES.items()}


def build_database(source: str | Path, db_path: str | Path) -> dict[str, int]:
    """Crée la base à partir du zip Kaggle ou d'un dossier de CSV. Renvoie le nombre de lignes par table."""
    source, db_path = Path(source), Path(db_path)
    tmp = None
    try:
        if source.suffix == ".zip":
            tmp = Path(tempfile.mkdtemp(prefix="olist-"))
            with zipfile.ZipFile(source) as z:
                z.extractall(tmp)
            root = tmp
        else:
            root = source
        csvs = _find_csvs(root)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        if db_path.exists():
            db_path.unlink()
        con = duckdb.connect(str(db_path))
        counts = {}
        for table, path in csvs.items():
            con.execute(f"CREATE TABLE {table} AS SELECT * FROM read_csv(?, header = true, auto_detect = true)", [str(path)])
            counts[table] = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        con.close()
        return counts
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


@dataclass
class QueryResult:
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    truncated: bool = False
    error: str | None = None
    elapsed_ms: int = 0


class ReadOnlyDB:
    """Connexion en lecture seule : pas d'écriture, pas d'accès aux fichiers, configuration verrouillée."""

    def __init__(self, db_path: str | Path):
        self.path = str(db_path)
        self.con = duckdb.connect(self.path, read_only=True,
                                  config={"enable_external_access": False, "lock_configuration": True})
        self._lock = threading.Lock()

    def run(self, sql: str, max_rows: int = MAX_ROWS, timeout_s: float = TIMEOUT_S) -> QueryResult:
        t0 = time.perf_counter()
        timer = threading.Timer(timeout_s, self.con.interrupt)
        with self._lock:
            timer.start()
            try:
                cur = self.con.execute(sql)
                cols = [d[0] for d in cur.description] if cur.description else []
                rows = cur.fetchmany(max_rows + 1)
                res = QueryResult(cols, rows[:max_rows], truncated=len(rows) > max_rows)
            except duckdb.InterruptException:
                res = QueryResult(error=f"requête interrompue après {timeout_s:.0f} s")
            except duckdb.Error as e:
                res = QueryResult(error=f"{type(e).__name__}: {str(e).splitlines()[0][:300]}")
            finally:
                timer.cancel()
        res.elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return res

    def close(self):
        self.con.close()
