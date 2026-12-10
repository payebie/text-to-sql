from txt2sql.llm import extract_sql
from txt2sql.pipeline import TextToSQL
from txt2sql.schema import introspect


def test_extract_sql_from_block_or_refusal():
    assert extract_sql("Voici :\n```sql\nSELECT 1;\n```") == ("SELECT 1", None)
    assert extract_sql("HORS_PERIMETRE : pas de données de marge.") == (None, "pas de données de marge.")


def test_schema_levels_add_descriptions_then_values(db):
    s = introspect(db)
    bare, rich, values = s.render("schema"), s.render("dictionnaire"), s.render("valeurs")
    assert "customer_unique_id" in bare and "Identifiant de la personne" not in bare
    assert "Identifiant de la personne" in rich and "Définitions métier" in rich
    assert "Valeurs : canceled, delivered, shipped." in values and "Valeurs :" not in rich


def test_answer_is_executed_and_summarized(db, fake_llm):
    llm = fake_llm(["```sql\nSELECT round(sum(price), 2) AS ca FROM order_items\n```", "Le chiffre d'affaires est de 355,50 BRL."])
    a = TextToSQL(db, llm).ask("Quel est le chiffre d'affaires ?")
    assert a.ok and a.rows == [[355.5]] and a.text.startswith("Le chiffre") and a.attempts == 1
    assert "Définitions métier" in llm.calls[0]["system"]


def test_guard_refusal_then_repair(db, fake_llm):
    llm = fake_llm(["```sql\nDELETE FROM orders\n```", "```sql\nSELECT count(*) FROM orders\n```"])
    a = TextToSQL(db, llm).ask("Combien de commandes ?", summarize=False)
    assert a.ok and a.attempts == 2 and a.rows == [[4]]
    assert "garde-fou" in llm.calls[1]["user"]


def test_execution_error_without_repair_is_reported(db, fake_llm):
    llm = fake_llm(["```sql\nSELECT colonne_inconnue FROM orders\n```"])
    a = TextToSQL(db, llm).ask("?", repair=False, summarize=False)
    assert not a.ok and a.error and a.attempts == 1


def test_out_of_scope_is_an_abstention(db, fake_llm):
    llm = fake_llm(["HORS_PERIMETRE : la base ne contient pas de coûts."])
    a = TextToSQL(db, llm).ask("Quelle est la marge nette ?")
    assert a.abstained and a.sql is None and "coûts" in a.reason


def test_journal_is_written(db, fake_llm, tmp_path):
    llm = fake_llm(["```sql\nSELECT 1 AS x\n```"])
    log = tmp_path / "q.jsonl"
    TextToSQL(db, llm, log_path=log).ask("test", summarize=False)
    assert '"question": "test"' in log.read_text(encoding="utf-8")
