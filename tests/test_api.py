from fastapi.testclient import TestClient

from txt2sql import api
from txt2sql.pipeline import TextToSQL


def test_ask_endpoint(db, fake_llm, monkeypatch):
    pipe = TextToSQL(db, fake_llm(["```sql\nSELECT count(*) AS n FROM orders\n```", "Il y a 4 commandes."]))
    monkeypatch.setattr(api, "get_pipeline", lambda: pipe)
    client = TestClient(api.app)
    assert client.get("/health").json() == {"status": "ok"}
    r = client.post("/ask", json={"question": "Combien de commandes ?"}).json()
    assert r["rows"] == [[4]] and r["answer"] == "Il y a 4 commandes." and not r["blocked"]
    assert client.post("/ask", json={"question": "Combien ?", "level": "autre"}).status_code == 422
