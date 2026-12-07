import csv
import io

from openpyxl import load_workbook

from tests.core.conftest import ask


def test_dashboard_lifecycle(client, analyst_h, metier_h, fake_ai, demo_ds_id):
    msg = ask(client, analyst_h, demo_ds_id, "CA par ville")
    r = client.post("/api/dashboards", json={"name": "Direction"}, headers=analyst_h)
    assert r.status_code == 201
    dash_id = r.json()["id"]
    assert [d["name"] for d in client.get("/api/dashboards", headers=analyst_h).json()] == ["Direction"]

    r = client.post(
        f"/api/dashboards/{dash_id}/widgets",
        json={"message_id": msg["id"], "title": "CA villes"},
        headers=analyst_h,
    )
    assert r.status_code == 201, r.text
    widget = r.json()
    assert (
        widget["title"] == "CA villes"
        and widget["sql"] == msg["sql"]
        and widget["datasource_id"] == demo_ds_id
    )
    assert widget["chart"]["type"] == "bar" and widget["result"]["row_count"] == 2 and widget["position"] == 1

    dash = client.get(f"/api/dashboards/{dash_id}", headers=analyst_h).json()
    assert [w["id"] for w in dash["widgets"]] == [widget["id"]]

    r = client.post(f"/api/widgets/{widget['id']}/refresh", headers=analyst_h)
    assert r.status_code == 200
    assert r.json()["result"]["row_count"] == 3 and fake_ai.sqls[-1] == msg["sql"]
    assert fake_ai.policies[-1].role == "analyst"

    # ownership
    assert client.get(f"/api/dashboards/{dash_id}", headers=metier_h).status_code == 404
    assert client.post(f"/api/widgets/{widget['id']}/refresh", headers=metier_h).status_code == 404
    assert client.delete(f"/api/widgets/{widget['id']}", headers=metier_h).status_code == 404
    other = client.post("/api/dashboards", json={"name": "Moi"}, headers=metier_h).json()
    r = client.post(
        f"/api/dashboards/{other['id']}/widgets", json={"message_id": msg["id"]}, headers=metier_h
    )
    assert r.status_code == 404  # cannot pin someone else's message

    assert client.delete(f"/api/widgets/{widget['id']}", headers=analyst_h).status_code == 204
    assert client.get(f"/api/dashboards/{dash_id}", headers=analyst_h).json()["widgets"] == []
    assert client.delete(f"/api/dashboards/{dash_id}", headers=analyst_h).status_code == 204
    assert client.get(f"/api/dashboards/{dash_id}", headers=analyst_h).status_code == 404


def test_cannot_pin_error_message(client, analyst_h, demo_ds_id):
    msg = ask(client, analyst_h, demo_ds_id, "boom")
    dash = client.post("/api/dashboards", json={"name": "D"}, headers=analyst_h).json()
    r = client.post(
        f"/api/dashboards/{dash['id']}/widgets", json={"message_id": msg["id"]}, headers=analyst_h
    )
    assert r.status_code == 400


def test_exports_are_valid_files(client, metier_h, fake_ai, demo_ds_id):
    msg = ask(client, metier_h, demo_ds_id, "CA par ville en 2024")

    r = client.get(f"/api/messages/{msg['id']}/export", params={"format": "csv"}, headers=metier_h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"] and ".csv" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0] == ["ville", "ca"] and rows[2] == ["Fès", "640.25"] and len(rows) == 4
    assert fake_ai.policies[-1].role == "metier"  # re-run under the requesting user's policy

    r = client.get(f"/api/messages/{msg['id']}/export", params={"format": "xlsx"}, headers=metier_h)
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    ws = wb["Résultats"]
    assert [c.value for c in ws[1]] == ["ville", "ca"] and ws["B2"].value == 1500.0
    assert "Requête" in wb.sheetnames

    r = client.get(f"/api/messages/{msg['id']}/export", params={"format": "pdf"}, headers=metier_h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF") and r.content.rstrip().endswith(b"%%EOF") and len(r.content) > 1500

    assert (
        client.get(
            f"/api/messages/{msg['id']}/export", params={"format": "doc"}, headers=metier_h
        ).status_code
        == 422
    )
    assert client.get("/api/messages/9999/export", headers=metier_h).status_code == 404


def test_pdf_handles_many_rows_and_columns():
    from app.services.exports import to_pdf

    cols = [f"col_{i}" for i in range(8)]
    rows = [[i, f"valeur <&> {i}", 1234.5 * i, None, "é", 0.1, "x" * 80, i] for i in range(500)]
    pdf = to_pdf(
        cols, rows, {"title": "Test", "question": "Q?", "sql": "SELECT *\nFROM t", "explanation": "E"}
    )
    assert pdf.startswith(b"%PDF")


def test_export_without_sql_is_rejected(client, analyst_h, demo_ds_id):
    msg = ask(client, analyst_h, demo_ds_id, "boom")
    assert client.get(f"/api/messages/{msg['id']}/export?format=csv", headers=analyst_h).status_code == 400
