import datetime as dt
from decimal import Decimal

from txt2sql.evaluate import Question, check_gold, compare, evaluate, summarize


def test_order_of_rows_only_matters_when_asked():
    g = [("SP", 2), ("RJ", 1)]
    p = [("RJ", 1), ("SP", 2)]
    assert compare(["s", "n"], g, ["s", "n"], p) == (True, True)
    assert compare(["s", "n"], g, ["s", "n"], p, ordered=True) == (False, False)


def test_column_order_and_rounding_are_tolerated():
    g = [("health_beauty", Decimal("220.004"))]
    p = [(220.0, "health_beauty")]
    assert compare(["cat", "ca"], g, ["ca", "cat"], p) == (True, True)


def test_extra_columns_count_only_for_the_lenient_score():
    g = [(220.0,), (105.5,)]
    p = [("health_beauty", 220.0), ("computers_accessories", 105.5)]
    assert compare(["ca"], g, ["cat", "ca"], p) == (False, True)


def test_different_values_or_row_counts_fail():
    assert compare(["n"], [(3,)], ["n"], [(4,)]) == (False, False)
    assert compare(["n"], [(3,)], ["n"], [(3,), (3,)]) == (False, False)


def test_dates_are_compared_as_text():
    g = [(dt.date(2018, 1, 1),)]
    assert compare(["d"], g, ["d"], [("2018-01-01",)])[0]


def test_check_gold_flags_broken_and_empty_references(db):
    qs = [Question("a", "x", "?", "SELECT count(*) FROM orders"), Question("b", "x", "?", "SELECT nope FROM orders"),
          Question("c", "x", "?", "SELECT * FROM orders WHERE 1 = 0"), Question("d", "hors", "?", None)]
    problems = check_gold(db, qs)
    assert len(problems) == 2 and problems[0].startswith("b") and "vide" in problems[1]


def test_evaluate_end_to_end_with_fake_model(db, fake_llm):
    from txt2sql.pipeline import TextToSQL
    llm = fake_llm(["```sql\nSELECT count(DISTINCT customer_id) FROM customers\n```",      # faux : customer_id
                    "```sql\nSELECT count(DISTINCT customer_unique_id) AS n FROM customers\n```",
                    "HORS_PERIMETRE : la base ne contient pas l'âge des clients."])
    pipe = TextToSQL(db, llm)
    qs = [Question("q1", "clients", "Combien de clients ?", "SELECT count(DISTINCT customer_unique_id) FROM customers"),
          Question("q2", "clients", "Combien de clients distincts ?", "SELECT count(DISTINCT customer_unique_id) FROM customers"),
          Question("q3", "hors", "Quel âge ont les clients ?", None)]
    rows = evaluate(pipe, qs, level="valeurs", repair=False)
    assert [r.exact for r in rows] == [False, True, False]
    s = summarize(rows)
    assert s["exact"] == 0.5 and s["abstained_out_of_scope"] == 1.0 and s["wrongly_abstained"] == 0
