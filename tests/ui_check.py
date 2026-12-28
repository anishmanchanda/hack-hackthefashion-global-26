"""Clicks through the page in a real browser. `--shots DIR` also saves screenshots."""
import os
import subprocess
import sys
import tempfile

from browser import ROOT, Browser, DOM, free_port, wait_http

shots = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
port = free_port()
env = {**{k: v for k, v in os.environ.items() if not k.startswith("CLOTHSY_")}, "MIRROR_DB": tempfile.mkdtemp() + "/r.db", "MIRROR_REQUESTS_PER_MINUTE": "0", "MIRROR_SAVED_DIR": str(ROOT / "data/saved")}
srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "mirror.server:app", "--port", str(port), "--log-level", "warning"], cwd=ROOT, env=env)
b = None


def step(name):
    print("ok ", name, flush=True)


def snap(name, full=False):
    if shots:
        b.js("Promise.all([...document.images].map(i => i.complete || new Promise(r => i.onload = i.onerror = r))).then(() => new Promise(r => setTimeout(r, 200)))")
        b.shot(f"{shots}/{name}.png", full)


def choose():
    b.js("document.querySelector('#result .choose').click()")
    assert b.js("document.querySelector('#chooser').open")


def pick(name, value):
    b.js(f"document.querySelector('#ask input[name={name}][value=\"{value}\"]').click()")


def fault(value, when="first"):
    b.js(f"{{const f=document.querySelector('#fault');f.value='{value}';f.dispatchEvent(new Event('change',{{bubbles:true}}));document.querySelector('input[name=when][value={when}]').click()}}")


def go():
    b.js("document.querySelector('#result').innerHTML='';document.querySelector('#go').click()")
    b.until("document.querySelector('#result .verdict h2') && !document.querySelector('#go').disabled")
    return b.js("document.querySelector('#result .verdict h2').textContent")


try:
    assert wait_http(f"http://127.0.0.1:{port}/api/health", srv, 60), "server did not start"
    try:
        b = Browser()
    except OSError:
        if shots:
            raise
        b = DOM()
    print("browser:", b.name)
    b.size(1360, 900)
    b.goto(f"http://127.0.0.1:{port}/")
    b.until("document.querySelector('#result .receipt')", 60)
    assert "trousers disappeared" in b.js("document.querySelector('#result .verdict').textContent")
    assert b.js("document.querySelector('#result .over img').alt.includes('AI-generated try-on')")
    assert b.js("document.querySelector('#result .caption').innerText.includes('Breton stripe')")
    assert b.js("document.querySelector('#result .mark.changed').textContent.includes('outfit')")
    assert b.js("!document.querySelector('#result .tabs')")
    assert b.js("!document.querySelector('#chooser').open")
    assert "4 of 5" in b.js("document.querySelector('#result .context').textContent")
    assert "0 of 2" in b.js("document.querySelector('#result .context').textContent")
    assert "Keep the original" in b.js("document.querySelector('#result .next-step').textContent")
    snap("0-saved-clothsy")
    assert b.js("document.querySelector('#result summary').textContent") == "Show the measurements"
    assert b.js("!document.querySelector('#result details').open")
    b.js("document.querySelector('#result summary').click()")
    assert b.js("document.querySelector('#result details').open && !!document.querySelector('#result .meter')")
    for label in ("Waist outline", "Hip outline"):
        assert label in b.js("document.querySelector('#result .receipt').textContent")
    snap("0-receipt", True)
    b.js("document.querySelector('.compare-title').click()")
    b.until("document.querySelector('#result .caption')?.textContent.includes('top only')")
    assert b.js("document.querySelector('#result .status').textContent") == "Matches"
    step("the saved Clothsy failure opens with visible AI label and mark, measurements collapsed")
    choose()
    b.js("{const m=document.querySelector('#record');m.value='ben_breton_0';m.dispatchEvent(new Event('change',{bubbles:true}))}")
    assert go() == "The try-on matches in the areas checked."
    assert b.js("!document.querySelector('#result details').open && !document.querySelector('#result .tabs')")
    step("a separate saved request passes with a fresh collapsed receipt")
    choose()
    b.js("document.querySelector('#shoulders').click()")
    b.until("document.querySelectorAll('#result .tabs button').length === 2")
    assert b.js("document.querySelector('#result .over img').alt.includes('Simulated')")
    assert b.js("document.querySelector('#result .verdict h2').textContent") == "The try-on matches in the areas checked."
    assert b.js("document.querySelector('#result .tabs').textContent.includes('Simulated retry')")
    assert b.js("document.querySelector('#result .report').textContent.includes('switched off')")
    snap("1-try-on")
    step("simulated shoulder example: rejected, retried, passed")

    b.js("document.querySelector('[data-i=\"0\"]').click()")
    assert b.js("document.querySelectorAll('#result .mark.changed').length") >= 1
    assert b.js("document.querySelector('#result .verdict .status').textContent") == "Rejected attempt"
    snap("2-rejected-attempt")
    b.js("document.querySelectorAll('.areas button')[1].click()")
    assert b.js("document.querySelector('.areas button[aria-pressed=true]').textContent === document.querySelector('.mark:not([hidden])').textContent")
    b.js("{const s=document.querySelector('#result input[type=range]');s.value=70;s.dispatchEvent(new Event('input'))}")
    assert b.js("document.querySelector('.stage').style.getPropertyValue('--x')") == "70%"
    step("the rejected attempt opens with its marks and the slider moves")

    choose()
    pick("person", "ben"); pick("garment", "wave-print"); fault("lose_print", "every")
    go()
    assert b.js("document.querySelector('#result .status').textContent") == "Held back"
    assert b.js("!!document.querySelector('.veil') && !document.querySelector('#result .stage input[type=range]')")
    assert b.js("document.querySelector('#result .report').textContent.includes('Simulated retry with the same deliberate change')")
    snap("3-held-back")
    b.js("document.querySelector('[data-open]').click()")
    assert not b.js("!!document.querySelector('.veil')")
    snap("4-held-back-opened")
    step("a render that fails twice is held back, then can be opened")

    choose()
    pick("garment", "forest-plain")
    assert b.js("document.querySelector('#fault').value") == "" and b.js("document.querySelector('#fault option[value=lose_print]').disabled")
    assert go() == "The try-on matches in the areas checked." and b.js("document.querySelectorAll('#result .tabs').length") == 0
    step("a plain garment cannot lose a print, and a faithful render passes first time")

    choose()
    b.js("document.querySelector('[data-upload=person]').click()")
    assert b.js("document.querySelector('#up').open")
    assert b.js("document.querySelector('#up .policy').innerText.includes('90 days')")
    b.js("""(async()=>{const t=new DataTransfer();t.items.add(new File([await (await fetch('/img/person/eva.jpg')).blob()],'me.jpg',{type:'image/jpeg'}));document.querySelector('#up-file').files=t.files;document.querySelector('#up-go').click()})()""")
    b.until("document.querySelector('#up-error').textContent.includes('Both confirmations')")
    b.js("document.querySelector('#up-agree').click();document.querySelector('#up-adult').click();document.querySelector('#up-go').click()")
    b.until("!document.querySelector('#up').open")
    assert b.js("document.querySelector('#people input:checked').value").startswith("upload:")
    go()
    step("an upload needs both confirmations, then can be used")
    b.js("document.querySelector('#wipe').click()")
    b.until("document.querySelector('#privacy-line').textContent.startsWith('Deleted')")
    assert not b.js("!!document.querySelector('.pick input[value^=\"upload:\"]')")
    step("images can be deleted")

    b.js("location.hash='own'")
    b.js("document.querySelector('#own-sample').click()")
    b.until("document.querySelectorAll('#own .pic.full').length === 3")
    b.js("document.querySelector('#own-form .primary').click()")
    b.until("document.querySelector('#own-result .receipt')")
    assert "Skin tone" in b.js("document.querySelector('#own-result .mark.changed').textContent")
    snap("5-check-a-render")
    step("an outside render can be checked")

    b.js("location.hash='catalogue'")
    b.js("document.querySelector('#batch-form .primary').click()")
    b.until("document.querySelector('#batch-out').innerText.includes('garments can be offered')", 90)
    assert b.js("document.querySelectorAll('#batch-out tbody tr').length") == 12
    assert b.js("document.querySelector('#batch-out .cell img').alt.includes('Simulated')")
    assert b.js("fetch(document.querySelector('#csv').href).then(r=>r.text()).then(t=>t.trim().split('\\n').length)") == 37
    b.js("scrollTo(0,0)"); snap("6-catalogue")
    step("the catalogue run finishes and exports")

    b.js("location.hash='tests'")
    b.until("document.querySelectorAll('#tests-out .faithful tbody tr').length === 5")
    assert b.js("document.querySelector('.saved-summary').textContent.includes('rejected')")
    assert b.js("document.querySelectorAll('#tests-out > .scroll table:not(.faithful) tbody tr').length") == 14
    assert b.js("document.querySelector('.faithful').textContent.includes('12% brighter')")
    assert b.js("document.querySelectorAll('.audit button[data-record]').length") == 7
    snap("7-test-results")
    b.js("document.querySelector('#tests-out .cases:last-of-type button').click()")
    b.until("document.querySelector('#case-out .receipt')")
    snap("8-test-case")
    b.js("document.querySelector('#case .close').click()")
    step("test results open and a case can be rebuilt")

    b.js("location.hash='about'"); snap("9-how-it-works")
    if not isinstance(b, DOM):
        b.size(390, 844, True)
        for p in ("try", "own", "catalogue", "tests", "about"):
            b.js(f"location.hash='{p}'")
            b.until(f"!document.querySelector('#{p}').hidden")
            assert b.js("document.documentElement.scrollWidth") <= 390, f"{p} scrolls sideways on a phone"
        b.js("location.hash='try'"); snap("10-phone", True)
        step("no page scrolls sideways at phone width")
    b.goto((ROOT / "dist/index.html").as_uri())
    b.until("document.querySelector('#result .mark.changed')")
    b.js("location.hash='tests'")
    b.until("document.querySelector('#tests-out details button')")
    b.js("document.querySelector('#tests-out .cases button').click()")
    b.until("document.querySelector('#case-out .receipt')")
    step("static replay opens with no server requests and shows saved test receipts")
    assert not b.errors, b.errors
    step("no script errors")
finally:
    if b:
        b.close()
    srv.terminate()
    srv.wait(10)
