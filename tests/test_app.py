import csv
import io
import json
import time
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import record_live
from fake_clothsy import Fake
from mirror import images, pipeline, server
from mirror.clothsy import ClothsyClient, ClothsyError, StartBudget
from mirror.garments import BY_ID as G, product_photo
from mirror.people import BY_ID as P, draw_person
from mirror.simulator import render_sample
from mirror.store import Runs, Sessions


REAL = Path(__file__).resolve().parent.parent / "data" / "saved"


def client_for(fake, **env):
    return ClothsyClient({"CLOTHSY_API_KEY": "k", "CLOTHSY_API_URL": fake.url, "CLOTHSY_BACKOFF_S": "0", "CLOTHSY_POLL_EVERY_S": "0", "CLOTHSY_RPM": "0", **env})


@pytest.fixture
def web():
    return TestClient(server.app)


@pytest.fixture(scope="module")
def pics():
    return {"photo": images.jpeg(draw_person(P["ana"])), "product": images.jpeg(product_photo(G["sun-print"])),
            "good": images.jpeg(render_sample(P["ana"], G["sun-print"], 5)), "bad": images.jpeg(render_sample(P["ana"], G["sun-print"], 5, "darken_skin"))}


# ---------- Clothsy adapter, over real localhost HTTP ----------

def test_try_on_follows_the_documented_steps(pics):
    with Fake() as f:
        assert client_for(f).try_on(pics["photo"], pics["product"], "Sun print tee") == f.img
        assert f.uploads == [pics["photo"], pics["product"]]
        assert f.bodies == [{"personImageId": "img_0", "garmentImageId": "img_1", "consent": True, "title": "Sun print tee"}]
        assert set(f.auth) == {"Bearer k"} and f.download_auth == [None]               # the key never goes to the download link


def test_retries_are_bounded(pics):
    with Fake(fail=[500, 429]) as f:
        assert client_for(f).try_on(b"a", b"b")
        assert len(f.keys) == 3 and len(set(f.keys)) == 1                              # a repeat is never a second paid try-on
        client_for(f).try_on(b"a", b"b")
        assert len(set(f.keys)) == 2                                                   # a new try-on is
    with Fake(fail=[500] * 9) as f:
        with pytest.raises(ClothsyError, match="3 attempts"):
            client_for(f).try_on(b"a", b"b")
        assert len(f.fail) == 6
    with Fake(fail=[402, 500]) as f:
        with pytest.raises(ClothsyError, match="Refused. .SOME_CODE"):
            client_for(f).try_on(b"a", b"b")
        assert len(f.fail) == 1


@pytest.mark.parametrize("mode,words,env", [("failed", "clear photo", {}), ("http", "no usable result link", {}),
                                            ("slow", "too long", {"CLOTHSY_TIMEOUT_S": ".3", "CLOTHSY_POLL_EVERY_S": ".05"})])
def test_unusable_replies_are_explained(mode, words, env):
    with Fake(mode) as f, pytest.raises(ClothsyError, match=words):
        client_for(f, **env).try_on(b"a", b"b")


def test_start_budget():
    r = StartBudget(2, window=.2)
    assert r.book() == r.book() == 0 and r.book() > 0
    time.sleep(.22)
    assert r.book() == 0


# ---------- retry rule ----------

def test_retry_then_show_or_hold():
    p, g = P["ana"], G["sun-print"]
    a, b = draw_person(p), product_photo(g)
    good, bad = (lambda n: render_sample(p, g, 20 + n)), (lambda n: render_sample(p, g, 20 + n, "lighten_skin"))
    t = pipeline.run(a, b, good)
    assert (t.status, len(t.attempts)) == ("shown", 1)
    t = pipeline.run(a, b, lambda n: bad(n) if n == 0 else good(n))
    assert (t.status, t.chosen, len(t.attempts)) == ("shown", 1, 2)
    assert (lambda t: (t.status, len(t.attempts)))(pipeline.run(a, b, bad)) == ("held", 2)

    def broken(n):
        if n:
            raise ClothsyError("quota")
        return bad(n)
    t = pipeline.run(a, b, broken)
    assert t.status == "held" and t.retry_error == "quota"


# ---------- server ----------

def test_simulator_flow(web):
    r = web.post("/api/tryon", json={"person": "ben", "garment": "picnic", "fault": "slim_face"}).json()
    assert r["status"] == "shown" and [a["receipt"]["outcome"] for a in r["attempts"]] == ["changed", "matches"]
    assert web.get(r["attempts"][0]["url"]).headers["content-type"] == "image/jpeg"
    assert TestClient(server.app).get(r["attempts"][0]["url"]).status_code == 404        # another visitor cannot open it
    assert web.delete("/api/session").json() == {"deleted": 2}
    assert web.get(r["attempts"][0]["url"]).status_code == 404


def test_live_flow_and_daily_cap(web, monkeypatch, tmp_path):
    body = {"person": "ana", "garment": "sun-print", "source": "live"}
    assert web.post("/api/tryon", json=body).status_code == 409
    with Fake(faults=["lighten_skin", None]) as f:
        monkeypatch.setattr(server, "clothsy", client_for(f))
        monkeypatch.setattr(server, "runs", Runs(tmp_path / "r.db"))
        monkeypatch.setattr(server, "LIVE_CAP", 2)
        r = web.post("/api/tryon", json=body).json()
        assert r["status"] == "shown" and len(r["attempts"]) == 2 and f.calls == 2
        assert f.bodies[0]["title"] == "Sunrise print T-shirt (top only)"
        r = web.post("/api/tryon", json=body)
        assert r.status_code == 502 and "limit" in r.json()["detail"] and f.calls == 2


def test_recorded_results_replay(web, monkeypatch, capsys):
    body = {"person": "ana", "garment": "sun-print", "source": "saved"}
    assert web.get("/api/config").json()["saved"] == [] and web.post("/api/tryon", json=body).status_code == 404
    with Fake() as f:
        assert record_live.main(["--yes", "--repeats", "2", "--out", str(server.SAVED)], client_for(f)) == 0
    assert "ana_sun-print_1: matches" in capsys.readouterr().out
    assert web.post("/api/tryon", json=body).json()["status"] == "shown" and len(web.get("/api/config").json()["saved"]) == 2


def test_real_clothsy_render_without_trousers_is_caught():
    saved = json.loads((REAL / "index.json").read_text())
    pair = [e for e in saved if (e["person"], e["garment"]) == ("ana", "breton")]
    make = lambda n: images.load((REAL / pair[n]["file"]).read_bytes(), max_side=1600)
    t = pipeline.run(draw_person(P["ana"]), product_photo(G["breton"]), make)
    first, second = (a.receipt for a in t.attempts)
    assert [d.check for d in first.decisions if d.outcome == "changed"] == ["outfit"]
    assert (second.outcome, t.status, t.chosen) == ("matches", "shown", 1)


def test_one_saved_render_is_not_shown_as_two_attempts(web, monkeypatch):
    monkeypatch.setattr(server, "SAVED", REAL)
    r = web.post("/api/tryon", json={"person": "chi", "garment": "breton", "source": "saved"}).json()
    assert r["status"] == "held" and len(r["attempts"]) == 1


def test_upload_rules(web, pics):
    up = lambda data, name="photo", **d: web.post("/api/upload", files={"file": ("x.jpg", data)}, data=d)
    assert up(pics["photo"], kind="person", consent="true").status_code == 422           # no 18+ confirmation
    ok = up(pics["photo"], kind="person", consent="true", adult="true")
    assert ok.status_code == 200
    assert up(pics["product"], kind="person", consent="true", adult="true").status_code == 422   # nobody in it
    assert up(b"not an image", kind="garment").status_code == 422
    shirt = up(pics["product"], kind="garment")
    r = web.post("/api/tryon", json={"person": ok.json()["id"], "garment": shirt.json()["id"]})
    assert r.status_code == 200 and len(r.json()["attempts"][0]["receipt"]["decisions"]) == 7
    assert TestClient(server.app).post("/api/tryon", json={"person": ok.json()["id"], "garment": "breton"}).status_code == 404


def test_check_any_render(web, pics):
    go = lambda res, **d: web.post("/api/check", files={"photo": pics["photo"], "product": pics["product"], "result": res}, data=d)
    yes = {"consent": "true", "adult": "true"}
    assert go(pics["good"]).status_code == 422
    assert go(pics["good"], **yes).json()["status"] == "shown"
    bad = go(pics["bad"], **yes).json()
    assert bad["status"] == "held" and [d["check"] for d in bad["attempts"][0]["receipt"]["decisions"] if d["outcome"] == "changed"] == ["skin"]


def test_batch_and_csv(web):
    q = {"people": ["ana", "ben"], "garments": ["breton", "sun-print", "tomato-plain"], "mistake_rate": .6, "seed": 1}
    b = web.post("/api/batch", json=q).json()
    end = time.time() + 60
    while (d := web.get(f"/api/batch/{b['id']}").json())["done"] < 6:
        assert time.time() < end
        time.sleep(.2)
    want = {"shown": 0, "caution": 1, "held": 2}
    for r in d["rows"]:
        worst = max(want[c["status"]] for c in r["cells"].values())
        assert r["advice"] == ("offer", "review", "hold")[worst]
    rows = list(csv.DictReader(io.StringIO(web.get(f"/api/batch/{b['id']}/export.csv").text)))
    assert len(rows) == 6 and all(r["render_source"] == "local simulator, not Clothsy" and r["skin_measure"] for r in rows)
    assert web.get(f"/api/batch/{b['id']}/{d['rows'][0]['cells']['ana']['thumb']}.jpg").status_code == 200


def test_case_page_matches_published_outcome(web):
    e = web.get("/api/evaluation").json()
    for c in [e["cases"][0], next(c for c in e["cases"] if c["fault"] == "shift_colour" and c["outcome"] == "changed")]:
        r = web.get("/api/case/" + c["id"]).json()
        assert r["attempts"][0]["receipt"]["outcome"] == c["outcome"]
        assert web.get(r["attempts"][0]["url"]).status_code == 200
    assert web.get("/api/case/test/nope/1").status_code == 404


def test_guards(web, monkeypatch):
    assert web.delete("/api/session", headers={"Origin": "https://evil.example"}).status_code == 403
    assert web.post("/api/tryon", json={"person": "ana", "garment": "tomato-plain", "fault": "lose_print"}).status_code == 422
    assert web.post("/api/tryon", json={"person": "zz", "garment": "breton"}).status_code == 404
    assert "default-src 'self'" in web.get("/").headers["content-security-policy"]
    monkeypatch.setattr(server, "PER_MINUTE", 1)
    server._limits.clear()
    assert [web.delete("/api/session").status_code for _ in range(2)] == [200, 429]
    server._limits.clear()


def test_sessions_expire_and_runs_hold_no_images(tmp_path):
    s = Sessions(ttl=.05)
    one = s.new()
    s.put(one, np.zeros((4, 4, 3), np.uint8))
    time.sleep(.08)
    assert s.get(one.id) is None and s._s == {}
    r = Runs(tmp_path / "x.db")
    r.add("simulator", "breton", "shown", 1, {"skin": ["matches", .4]})
    assert [c[1] for c in r.db.execute("PRAGMA table_info(runs)")] == ["id", "day", "source", "garment", "status", "attempts", "measures"]


def test_exif_rotation_and_metadata():
    im = Image.new("RGB", (400, 200), (200, 30, 30))
    ex = im.getexif(); ex[0x0112] = 6; ex[0x010E] = "secret place"
    b = io.BytesIO(); im.save(b, "JPEG", exif=ex)
    out = images.load(b.getvalue())
    assert out.shape[:2] == (400, 200) and b"secret" not in images.jpeg(out)
