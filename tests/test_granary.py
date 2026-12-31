import base64
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import alerts, codes, db, lookup
from app.main import app

BEANS = {"name": "Baked Beans", "brand": "Bush", "category": "food", "servings": 6, "kcal": 150,
         "protein": 7, "carbs": 30, "fat": 1, "source": "test"}


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("GRANARY_DB", str(tmp_path / "g.db"))
    monkeypatch.setattr(lookup, "lookup", lambda code: dict(BEANS) if code == "039400016144" else None)
    monkeypatch.setattr(alerts, "scheduler", lambda stop: None)
    with TestClient(app, headers={"X-Granary": "1"}) as c:
        yield c


def scan(api, code="039400016144", mode="in", **kw):
    r = api.post("/api/scan", json={"code": code, "mode": mode, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def day(n):
    return (date.today() + timedelta(days=n)).isoformat()


# --- barcodes ---

@pytest.mark.parametrize("raw,want", [
    ("039400016144", "039400016144"), ("0039400016144", "039400016144"), ("00039400016144", "039400016144"),
    ("04252614", "042100005264"),        # UPC-E, last digit 1: published GS1 example
    ("96385074", "96385074"),            # EAN-8 stays as it is
    ("grn-000001", "GRN-000001"),
])
def test_normalise(raw, want):
    assert codes.normalise(raw) == want


def test_upce_all_rules_give_valid_codes():
    for last in range(10):
        found = [codes.expand_upce(f"012345{last}{c}") for c in range(10)]
        assert len([f for f in found if f]) == 1


GTIN = "00305730150200"


@pytest.mark.parametrize("raw,due", [
    (f"01{GTIN}17280331", "2028-03-31"),
    (f"01{GTIN}17280200", "2028-02-29"),                      # day 00 = end of month
    (f"]d201{GTIN}21ABC123\x1d1728033110LOT9", "2028-03-31"),  # serial first, then expiry
    (f"01{GTIN}15280101", "2028-01-01"),
    (f"01{GTIN}10LOT17280331", None),                         # inside the lot number: not a date
    (f"01{GTIN}17289931", None),
])
def test_gs1(raw, due):
    s = codes.parse(raw)
    assert (s.code, s.due_on) == ("305730150200", due)


# --- lookups ---

def test_off_per_serving():
    p = lookup.from_off({"product_name": "Beans", "brands": "A,B", "product_quantity": 794, "serving_quantity": "130",
                         "nutriments": {"energy-kcal_serving": 150, "proteins_100g": 5}})
    assert p["servings"] == 6.11 and p["kcal"] == 150 and p["protein"] == 6.5 and p["fat"] is None


def test_off_without_serving_size_uses_100g():
    p = lookup.from_off({"product_name": "Rice", "product_quantity": 1000, "nutriments": {"energy-kcal_100g": 360}})
    assert p["servings"] * p["kcal"] == 3600


def test_off_calories_unknown_is_not_zero():
    assert lookup.from_off({"product_name": "Mystery"})["kcal"] is None


def test_ndc():
    assert "0573-0150-20" in lookup.ndc_candidates("305730150200")
    assert lookup.ndc_candidates("039400016144") == []


# --- stock ---

def test_check_in_and_totals(api):
    r = scan(api)
    assert r["status"] == "in" and r["product"]["qty"] == 1
    scan(api, "0039400016144", qty=9)
    s = api.get("/api/summary").json()
    assert s["food"]["kcal"] == 9000 and s["food"]["days"] == 4.5 and s["food"]["protein"] == 420
    api.put("/api/settings", json={"household": [{"label": "Adults", "count": 2, "kcal": 2000},
                                                 {"label": "Kids", "count": 1, "kcal": 1000}]})
    assert api.get("/api/summary").json()["food"]["days"] == pytest.approx(1.8)


def test_check_out_takes_soonest_first(api):
    scan(api, qty=2, due_on=day(400))
    scan(api, qty=2, due_on=day(10))
    scan(api, qty=1)
    r = scan(api, mode="out", qty=3)
    assert [(t["qty"], t["due_on"]) for t in r["taken"]] == [(2, day(10)), (1, day(400))]
    assert api.post(f"/api/txns/{r['txn']}/undo").json()["product"]["qty"] == 5
    assert api.post(f"/api/txns/{r['txn']}/undo").status_code == 409


def test_check_out_more_than_stock_changes_nothing(api):
    scan(api)
    r = api.post("/api/scan", json={"code": "039400016144", "mode": "out", "qty": 2})
    assert r.status_code == 409 and "Only 1" in r.json()["detail"]
    assert api.get("/api/products").json()[0]["qty"] == 1


def test_undo_check_in_after_use_is_refused(api):
    r = scan(api)
    scan(api, mode="out")
    assert api.post(f"/api/txns/{r['txn']}/undo").status_code == 409


def test_redate_moves_only_that_scan(api):
    scan(api, qty=3)
    r = scan(api)
    api.post(f"/api/txns/{r['txn']}/date", json={"due_on": day(50)})
    lots = api.get(f"/api/products/{r['product']['id']}").json()["lots"]
    assert [(l["qty"], l["due_on"]) for l in lots] == [(1, day(50)), (3, None)]
    api.post(f"/api/txns/{r['txn']}/undo")
    assert api.get("/api/products").json()[0]["qty"] == 3


def test_unknown_offline_and_control(api, monkeypatch):
    assert scan(api, "012345678905")["reason"] == "not_found"

    def down(code):
        raise lookup.Offline
    monkeypatch.setattr(lookup, "lookup", down)
    assert scan(api, "012345678905")["reason"] == "offline"
    assert scan(api, "granary-out")["action"] == "out"


def test_removed_location(api):
    assert api.post("/api/scan", json={"code": "039400016144", "mode": "in", "location_id": 99}).status_code == 409


def test_custom_code_case_and_labels(api):
    p = api.post("/api/products", json={"name": "<b>9mm</b> FMJ", "category": "ammo", "rounds": 50, "caliber": "9mm"}).json()
    assert p["codes"][0]["code"] == "GRN-000001"
    api.post(f"/api/products/{p['id']}/codes", json={"code": "012345678905", "qty": 10})
    scan(api, "012345678905")
    assert api.get("/api/summary").json()["ammo"] == {"9mm": 500}
    assert api.post(f"/api/products/{p['id']}/codes", json={"code": "012345678905"}).status_code == 409
    page = api.get(f"/labels/{p['id']}").text
    assert "<b>" not in page and page.count("<svg") == 4
    assert api.get("/labels/cards").text.count("<svg") == 6
    assert "style=" not in api.get("/labels/cards").text  # the security policy would block it


def test_water_rotation(api):
    p = api.post("/api/products", json={"name": "Jug", "category": "water", "gallons": 5, "rotate_days": 180}).json()
    r = scan(api, p["codes"][0]["code"], qty=4)
    assert r["due_on"] == day(180)
    lot = r["product"]["lots"][0]
    api.put(f"/api/lots/{lot['id']}", json={"qty": 4, "due_on": day(-1), "location_id": None})
    s = api.get("/api/summary").json()
    assert s["water"]["days"] == 20 and s["due"][0]["days_left"] == -1
    assert api.post(f"/api/lots/{lot['id']}/rotate").json()["due_on"] == day(180)


def test_incomplete_and_low(api):
    p = api.post("/api/products", json={"name": "Mystery can", "category": "food", "min_qty": 5}).json()
    scan(api, p["codes"][0]["code"])
    s = api.get("/api/summary").json()
    assert s["incomplete"][0]["name"] == "Mystery can" and s["low"][0]["qty"] == 1


def test_bad_input(api):
    for bad in ({"qty": -1}, {"qty": 0}, {"due_on": "nope"}):
        assert api.post("/api/scan", json={"code": "1", "mode": "in", **bad}).status_code == 422
    assert api.put("/api/settings", json={"alert_time": "25:00"}).status_code == 422


def test_export_blocks_formulas(api):
    p = api.post("/api/products", json={"name": "=1+1", "category": "other"}).json()
    scan(api, p["codes"][0]["code"])
    assert "'=1+1" in api.get("/api/export.csv").text


# --- security ---

def test_changes_need_header(api):
    assert api.post("/api/scan", json={"code": "1", "mode": "in"}, headers={"X-Granary": ""}).status_code == 403


def test_password(api, monkeypatch):
    monkeypatch.setenv("GRANARY_PASSWORD", "hunter2")
    assert api.get("/api/summary").status_code == 401
    assert api.get("/api/summary", auth=("x", "wrong")).status_code == 401
    assert api.get("/api/summary", auth=("x", "hunter2")).status_code == 200
    assert api.get("/api/health").status_code == 200


def test_secrets_stay_on_the_server(api):
    with db.connect() as c:
        db.put_settings(c, {"gmail_refresh_token": "SECRET1", "gmail_client_secret": "SECRET2"})
    assert "SECRET3" not in api.put("/api/settings", json={"ntfy_token": "SECRET3"}).text
    assert "SECRET" not in api.get("/api/settings").text


# --- alerts ---

def test_digest_once_per_threshold_and_retry(api, monkeypatch):
    sent, fail = [], [True]

    def send(s, title, text):
        if fail[0]:
            raise alerts.AlertError("down")
        sent.append(text)
    monkeypatch.setitem(alerts.SENDERS, "ntfy", send)
    api.put("/api/settings", json={"ntfy_topic": "t"})
    scan(api, due_on=day(29))
    assert alerts.run() == {"ntfy": "down"}
    assert api.get("/api/summary").json()["alert_errors"] == ["down"]
    fail[0] = False
    alerts.run()
    alerts.run()
    assert len(sent) == 1 and "Bush Baked Beans" in sent[0] and "in 29 days" in sent[0]
    alerts.run(date.today() + timedelta(days=22))
    alerts.run(date.today() + timedelta(days=29))
    alerts.run(date.today() + timedelta(days=30))
    assert len(sent) == 3 and "(today)" in sent[2]


def test_gmail_flow(api, monkeypatch):
    calls = []

    class Reply:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    def post(url, **kw):
        calls.append((url, kw))
        return Reply({"access_token": "at", "refresh_token": "rt"})
    monkeypatch.setattr(alerts.httpx, "post", post)
    url = api.post("/api/gmail/start", json={"client_id": "x.apps.googleusercontent.com", "client_secret": "s"}).json()["url"]
    state = url.split("state=")[1].split("&")[0]
    assert "gmail.send" in url and "code_challenge_method=S256" in url
    assert api.post("/api/gmail/finish", json={"url": "http://127.0.0.1:8420/?code=c&state=wrong"}).status_code == 502
    assert not calls
    assert api.post("/api/gmail/finish", json={"url": f"http://127.0.0.1:8420/?code=c&state={state}"}).status_code == 200
    api.put("/api/settings", json={"gmail_to": "a@example.com"})
    assert api.post("/api/alerts/test/gmail").status_code == 200
    raw = base64.urlsafe_b64decode(calls[-1][1]["json"]["raw"]).decode()
    assert "To: a@example.com" in raw and calls[-1][1]["headers"]["Authorization"] == "Bearer at"
    assert json.dumps(api.get("/api/settings").json()).count("rt") == 0 or api.get("/api/settings").json()["gmail_connected"]


def test_brand_files_are_served(api):
    page = api.get("/").text
    css = api.get("/style.css").text
    paths = [p.split('"')[0] for p in page.split('"/')[1:]] + ["brand/" + u.split(")")[0] for u in css.split("url(brand/")[1:]]
    paths += [i["src"][1:] for i in api.get("/site.webmanifest").json()["icons"]] + ["brand/mark-black.svg"]
    assert len(paths) >= 12
    for p in paths:
        assert api.get("/" + p).status_code == 200, p
    assert "fonts.g" not in page + css  # must work offline
