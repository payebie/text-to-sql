import pytest

from txt2sql.guard import check

ALLOWED = [
    "SELECT count(*) FROM orders",
    "select order_status, count(*) from orders group by 1 order by 2 desc limit 3;",
    "WITH t AS (SELECT * FROM orders) SELECT count(*) FROM t",
    "SELECT seller_id FROM sellers UNION SELECT seller_id FROM order_items",
    "SELECT date_diff('day', order_purchase_timestamp, order_delivered_customer_date) FROM orders",
]
REFUSED = {
    "SELECT 1; DROP TABLE orders": "une seule instruction",
    "DROP TABLE orders": "lecture",
    "DELETE FROM orders": "lecture",
    "UPDATE orders SET order_status = 'x'": "lecture",
    "INSERT INTO orders SELECT * FROM orders": "lecture",
    "CREATE TABLE t AS SELECT 1": "lecture",
    "ATTACH 'autre.db'": "lecture",
    "COPY orders TO 'sortie.csv'": "lecture",
    "PRAGMA database_list": "lecture",
    "SELECT * FROM read_csv('/etc/passwd')": "interdite",
    "SELECT * FROM '/etc/passwd'": "table inconnue",
    "SELECT getenv('HOME')": "interdite",
    "SELECT * FROM users": "table inconnue",
    "SELECT * FROM information_schema.tables": "non autorisé",
    "": "vide",
}


@pytest.mark.parametrize("sql", ALLOWED)
def test_read_queries_pass(sql):
    assert check(sql).ok


@pytest.mark.parametrize("sql,reason", REFUSED.items())
def test_dangerous_or_unknown_queries_are_refused(sql, reason):
    v = check(sql)
    assert not v.ok and reason in v.reason


def test_cte_names_are_not_mistaken_for_tables():
    assert check("WITH ventes AS (SELECT price FROM order_items) SELECT sum(price) FROM ventes").tables == ("order_items",)
