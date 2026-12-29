"""Real-browser check of the scripted-model demo (needs `pip install playwright` and Google Chrome; NOT run by pytest).

    python tests/smoke/browser_check.py [BASE_URL] [SCREENSHOT_DIR]      default: http://localhost:8501 and ./browser-shots

Drives real Chrome: banner, input limit, processing a claim, override validation, a second browser that must not see the first
one's claim, a reload (new session), that the browser only ever talks to the UI host, and the console for errors.
The model behind the page is SCRIPTED: nothing here measures accuracy. Use it again after a deployment, with the public URL.
"""
import os
import re
import sys

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8501"
OUT = (sys.argv[2] if len(sys.argv) > 2 else "browser-shots").rstrip("/") + "/"
os.makedirs(OUT, exist_ok=True)
HOST = re.sub(r"^\w+://", "", BASE).split("/")[0]
res=[]
def check(name, ok, extra=""):
    res.append(ok); print(("PASS  " if ok else "FAIL  ")+name+(f"  [{extra}]" if extra else ""))
with sync_playwright() as p:
    b=p.chromium.launch(channel="chrome", headless=True)
    print("browser:", b.version)
    ctx=b.new_context(viewport={"width":1400,"height":1000}); pg=ctx.new_page()
    errors=[]; hosts=set()
    pg.on("console", lambda m: errors.append(m.text) if m.type=="error" else None)
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("request", lambda r: hosts.add(re.sub(r"^\w+://","",r.url).split("/")[0]))
    pg.goto(BASE, wait_until="domcontentloaded")
    pg.get_by_text("SCRIPTED-MODEL DEMO").first.wait_for(timeout=45000)
    banner=pg.get_by_text("SCRIPTED-MODEL DEMO").first
    check("banner is visible on first load", banner.is_visible())
    txt=banner.inner_text()
    check("banner says canned / not a real AI / synthetic only / deleted after 60 minutes",
          all(s in txt for s in ("canned","not produced by a real AI model","Synthetic data only","60 minutes")))
    box=banner.bounding_box(); check("banner is at the top of the main area", box is not None and box["y"] < 200, f"y={box and round(box['y'])}")
    pg.get_by_text(re.compile("Scripted demo: start your text")).wait_for(timeout=30000)
    check("sample dropdown is replaced by the scripted-demo hint", pg.get_by_text(re.compile("Scripted demo: start your text")).is_visible() and pg.get_by_text("Load a sample").count()==0)
    pg.get_by_role("button", name="Process claim").wait_for(timeout=30000)  # the page is fully drawn
    pg.screenshot(path=OUT+"1-first-load.png")
    ta=pg.get_by_label("Claim text")
    ta.click(); ta.press_sequentially("x"*2100, delay=0)
    n=len(ta.input_value()); check("text box stops at the 2000-character limit when typing", n==2000, f"typed 2100, kept {n}")
    ta.fill("")
    ta.fill("CLEAR: rear-ended at a junction."); ta.press("Control+Enter")
    pg.get_by_role("button", name="Process claim").click()
    pg.get_by_text("Produced by: the AI model").wait_for(timeout=45000)
    body=pg.inner_text("body")
    check("a claim is processed and awaits review", bool(re.search(r"Claim \w+.*awaiting review", body, re.S)) or "Your decision" in body)
    check("source is shown as the AI model (the scripted one) with an uncalibrated confidence label", "Produced by: the AI model" in body and "uncalibrated" in body)
    check("the facts table can be opened", pg.get_by_text(re.compile("What the rules checked")).count()>0)
    pg.mouse.move(800, 500); pg.mouse.wheel(0, -4000); pg.wait_for_timeout(500)  # scroll to the top
    pg.screenshot(path=OUT+"2-covered-awaiting-review.png")
    pg.get_by_text("Override: choose a different decision").click()
    pg.get_by_label(re.compile("Justification")).fill("short")
    pg.get_by_label("Your name or ID").fill("browser-check")
    pg.get_by_role("button", name="Submit decision").click()
    pg.get_by_text(re.compile("meaningful justification")).wait_for(timeout=20000)
    check("an override without a real justification is refused in the browser", True)
    pg.get_by_label(re.compile("Justification")).fill("Photos show the damage is pre-existing, so we override.")
    pg.get_by_role("button", name="Submit decision").click()
    pg.get_by_text(re.compile("Closed: ")).first.wait_for(timeout=20000)
    pg.get_by_text(re.compile("AI recommended: covered")).wait_for(timeout=20000)  # rendered just after the success banner
    body=pg.inner_text("body")
    check("override closes the claim and keeps the AI recommendation visible", "AI recommended: covered" in body)
    pg.mouse.move(800, 500); pg.mouse.wheel(0, -4000); pg.wait_for_timeout(500)
    pg.screenshot(path=OUT+"3-closed-after-override.png")
    # a second, separate browser
    ctx2=b.new_context(viewport={"width":1400,"height":1000}); p2=ctx2.new_page()
    p2.goto(BASE, wait_until="domcontentloaded"); p2.get_by_text("SCRIPTED-MODEL DEMO").first.wait_for(timeout=45000)
    p2.wait_for_timeout(2500); body2=p2.inner_text("body")
    check("a second browser shows the banner", p2.get_by_text("SCRIPTED-MODEL DEMO").first.is_visible())
    check("a second browser does NOT see the first browser's claim", "Closed" not in body2 and "browser-check" not in body2 and "Claim abc" not in body2 and re.search(r"CMP-\d+", body2) is None, "no policy numbers or closed claims listed")
    p2.get_by_role("button", name="Process claim").wait_for(timeout=30000)
    p2.screenshot(path=OUT+"4-second-browser-empty-queue.png")
    # reload creates a new session: the first browser's claim disappears from view
    pg.reload(); pg.get_by_text("SCRIPTED-MODEL DEMO").first.wait_for(timeout=45000); pg.wait_for_timeout(2500)
    check("after a reload (a new session) the earlier claim is no longer listed", re.search(r"CMP-\d+", pg.inner_text("body")) is None)
    check("the browser only ever talked to the UI host, never to the API", hosts <= {HOST}, str(sorted(hosts)))
    bad=[e for e in errors if not re.search(r"favicon|net::ERR_ABORTED|WebSocket|ResizeObserver", e)]
    check("no JavaScript errors in the console", not bad, "; ".join(bad)[:200])
    b.close()
print(f"\n{sum(res)}/{len(res)} browser checks passed")
sys.exit(0 if all(res) else 1)
