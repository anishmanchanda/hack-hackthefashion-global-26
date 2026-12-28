import json

import cv2
import numpy as np
import pytest

from mirror import evaluation as ev
from mirror.checks import CHECKS, THRESHOLDS, check, judge, load_thresholds, measure, outline, product_mask
from mirror.garments import BY_ID as G, product_photo
from mirror.landmarks import Landmarks, detect
from mirror.people import BY_ID as P, PEOPLE, draw_person, joints
from mirror.simulator import render_sample


def outcome(rec, name):
    return next(d for d in rec.decisions if d.check == name)


@pytest.mark.parametrize("p", PEOPLE, ids=lambda p: p.id)
def test_landmarks_are_near_the_drawn_joints(p):
    lm = detect(draw_person(p))
    assert lm.face is not None and lm.face.shape == (468, 2)
    for k, v in joints(p).items():
        assert np.linalg.norm(lm.pose[k] - v) < 16, k


def test_blank_image_is_unsure_not_a_verdict():
    blank = np.full((720, 480, 3), 200, np.uint8)
    rec = check(blank, product_photo(G["breton"]), blank)
    assert rec.outcome == "unsure" and all(d.outcome == "unsure" and d.reason for d in rec.decisions)


@pytest.mark.parametrize("fault,garment,name", [
    ("narrow_shoulders", "sun-print", "body"), ("slim_face", "breton", "face"), ("lighten_skin", "picnic", "skin"), ("darken_skin", "leaf-print", "skin"),
    ("move_arm", "polka", "pose"), ("shift_colour", "forest-plain", "colour"), ("lose_print", "wave-print", "pattern"), ("garble_print", "slogan", "pattern"),
    ("invent_print", "tomato-plain", "pattern"), ("drop_trousers", "breton", "outfit")])
def test_each_strong_change_is_named_and_marked(fault, garment, name):
    p, g = P["ana"], G[garment]
    rec = check(draw_person(p), product_photo(g), render_sample(p, g, 11, fault))
    d = outcome(rec, name)
    assert rec.outcome == "changed" and d.outcome == "changed" and d.reason
    x, y, w, h = d.mark
    assert 0 <= x <= 1 and 0 <= y <= 1 and w > 0 and h > 0 and x + w <= 1.001 and y + h <= 1.001


def test_loose_clothes_are_never_proof_of_a_changed_body():
    p, g = P["ana"], G["lilac-loose"]
    a, b, r = draw_person(p), product_photo(g), render_sample(p, g, 5, "narrow_shoulders")
    assert outcome(check(a, b, r, loose=False), "body").outcome == "changed"
    d = outcome(check(a, b, r, loose=True), "body")
    assert d.outcome == "unsure" and "Loose" in d.reason


def test_room_light_is_not_mistaken_for_skin_or_fabric():
    p, g = P["dev"], G["leaf-print"]
    r = render_sample(p, g, 3)
    dim = np.clip((r / 255.) ** 2.2 * [.72, .76, .84], 0, 1) ** (1 / 2.2) * 255
    m, light = measure(draw_person(p), product_photo(g), dim.astype(np.uint8))
    lim = load_thresholds()
    assert light["ok"] and light["gain"][0] < .85
    assert m["skin"]["value"] <= lim["skin"][0] and m["colour"]["value"] <= lim["colour"][0]


def test_replaced_background_makes_colour_unsure():
    p, g = P["ana"], G["breton"]
    r = render_sample(p, g, 3)
    keep = (detect(r).person > .5)[..., None]
    y, x = np.mgrid[0:720, 0:480]
    new = np.stack([(x * 7) % 200 + 25, (y * 5) % 200 + 25, (x * y) % 190 + 30], -1)
    rec = check(draw_person(p), product_photo(g), np.where(keep, r, new).astype(np.uint8))
    assert not rec.lighting["ok"]
    assert outcome(rec, "skin").outcome == outcome(rec, "colour").outcome == "unsure"


def test_render_at_another_size_gives_the_same_verdict():
    p, g = P["chi"], G["sun-print"]
    r = cv2.resize(render_sample(p, g, 8), (720, 1080), interpolation=cv2.INTER_CUBIC)
    assert check(draw_person(p), product_photo(g), r).outcome == "matches"


def test_product_mask():
    m = product_mask(product_photo(G["wave-print"]))       # off-white on off-white
    assert m is not None and .3 < m.mean() < .7
    assert product_mask(np.random.default_rng(1).integers(0, 255, (300, 300, 3), np.uint8)) is None


def test_judge_boundaries():
    lim = {k: [2., 3.] for k in ev.FLOORS}
    base = {"value": 0., "unit": "", "signed": -1., "part": "left forearm", "kind": "patterned", "similarity": .9, "contrast_kept": 1., "ruler": "photo"}
    for v, want in ((2., "matches"), (2.01, "unsure"), (3., "changed")):
        for name in CHECKS:
            rec = judge({k: {**base, "value": v if k == name else 0.} for k in CHECKS}, {"ok": True}, lim)
            assert outcome(rec, name).outcome == want and rec.outcome == want
    for joints_moved, want in ((-.5, "unsure"), (4., "unsure"), (-4., "changed")):
        both = judge({k: {**base, "part": "left upper arm", "signed": -9., "by_joints": joints_moved, "value": 9. if k in ("body", "pose") else 0.} for k in CHECKS}, {"ok": True}, lim)
        assert outcome(both, "body").outcome == want and both.outcome == "changed"


def test_published_numbers_follow_from_the_saved_measurements():
    import evaluate
    d = json.loads((THRESHOLDS.parent / "measurements.json").read_text())
    pub = json.loads((THRESHOLDS.parent / "evaluation.json").read_text())
    limits, res = evaluate.compute(d["calibration"], d["test"])
    assert limits == load_thresholds()
    assert json.loads(json.dumps(res)) == {k: pub[k] for k in res}
    assert pub["clean"]["n"] == ev.N_CLEAN and pub["altered"]["n"] == ev.N_PER_FAULT * len(ev.FAULTS)


@pytest.mark.parametrize("cid", ["cal/clean/7", "test/clean/40", "test/shift_colour/3", "test/narrow_shoulders/9", "test/invent_print/2"])
def test_saved_measurements_can_be_rebuilt(cid):
    import evaluate
    d = json.loads((THRESHOLDS.parent / "measurements.json").read_text())
    old = next(r for r in d["calibration"] + d["test"] if r["id"] == cid)
    new = evaluate.run(cid)
    for k, m in old["metrics"].items():
        assert new["metrics"][k]["value"] == pytest.approx(m["value"], abs=1.), k


def test_groups_do_not_share_people():
    ids = {g: {ev.case(c)["person"] for c in (f"{g}/clean/{i}" for i in range(12))} for g in ev.SALT}
    assert not ids["cal"] & ids["test"] and not ids["dev"] & ids["test"] and not ids["cal"] & ids["dev"]
    for bad in ("test/clean/9999", "x/clean/1", "cal/slim_face/1", "test/nope/1", "test/clean"):
        with pytest.raises(KeyError):
            ev.case(bad)


@pytest.mark.parametrize("fault,part,amount", [("slim_waist", "waist", .15), ("narrow_hips", "hips", .18)])
def test_local_narrowing(fault, part, amount):
    p, g = P["ana"], G["breton"]
    inputs = draw_person(p), product_photo(g), render_sample(p, g, 17901, fault, amount)
    # This warp moves the arms too. The shirt edge is never a body measurement.
    for loose in (True, False):
        rec = check(*inputs, loose=loose)
        d = outcome(rec, part)
        assert d.outcome == "not_checked" and d.reason == "Covered by the top."
        assert d.value is None and d.limit is None and d.mark is None
        arms = outcome(rec, "arms")
        assert arms.outcome == "changed" and arms.data["signed"] < 0 and arms.mark


def test_covered_bands_are_visible_but_do_not_vote():
    p, g = P["ana"], G["lilac-loose"]
    rec = check(draw_person(p), product_photo(g), render_sample(p, g, 5), loose=True)
    assert rec.outcome == "matches"
    assert {d.check for d in rec.decisions if d.outcome == "not_checked"} == {"waist", "hips"}
    score = rec.score
    rec.decisions = [d for d in rec.decisions if d.outcome != "not_checked"]
    assert rec.score == score


def band_sample(width, material, trousers=(33, 58, 72)):
    pose = {s+"_"+k: np.array([100+dx, y]) for s, dx in (("l", 15), ("r", -15))
            for k, y in (("sh", 50), ("hip", 150), ("kn", 230))}
    lm = Landmarks(pose, dict.fromkeys(pose, 1.), np.tile([100., 20.], (468, 1)), np.zeros((250, 200)))
    img = np.full((250, 200, 3), 240, np.uint8)
    skin, top = (180, 125, 72), (150, 35, 80)
    img[:40] = skin
    img[40:105] = top
    img[105:165] = {"skin": skin, "top": top, "trousers": trousers, "other": (80, 140, 70)}[material]
    img[165:] = trousers
    lm.person[:, 100-width:101+width] = 1.
    return img, lm


@pytest.mark.parametrize("part", ["waist", "hips"])
@pytest.mark.parametrize("material", ["skin", "trousers"])
def test_outline_requires_the_same_visible_material_in_both_views(part, material):
    a, lp = band_sample(32, material)
    b, lr = band_sample(26, material)
    light = dict(ok=True, gain=[1., 1., 1.])
    m = outline(a, b, lp, lr, light, part)
    assert m["material"] == material and m["signed"] == pytest.approx(-18.75) and m["mark"]
    top, _ = band_sample(26, "top")
    assert outline(a, top, lp, lr, light, part)["covered"]
    assert outline(top, b, lp, lr, light, part)["covered"]
    for other in (band_sample(26, "other"), band_sample(26, "trousers", (28, 108, 102))):
        m = outline(a, other[0], lp, other[1], light, part)
        assert m["value"] is None and "why" in m
