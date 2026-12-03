"""Retake the README screenshots in docs/ from the locally running app.

    .venv/Scripts/streamlit.exe run app.py          # in another terminal
    .venv/Scripts/python.exe docs/take_screenshots.py [name ...]

Drives headless Chrome through the DevTools Protocol, with the `websockets` package that
Streamlit already installs. Each page is loaded twice, so the web fonts are cached before
the charts measure their labels: on a first load Vega can measure with a fallback font and
clip axis labels. Crop rows are measured with JavaScript in the same page, at 1.5x scale,
then trimmed and saved as 256-colour PNGs to keep the files small.
"""
import asyncio, base64, io, json, os, subprocess, sys, tempfile, urllib.request
from PIL import Image, ImageChops
import websockets

CHROME = os.environ.get("CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
PROFILE = tempfile.mkdtemp(prefix="dowsing-shots-")
DOCS = os.path.dirname(os.path.abspath(__file__))
B = "http://localhost:8501"
SCALE = 1.5
# name, path, JS returning [top, bottom] in page px
CAT = """(() => { const st = document.querySelector('[data-testid=stMain]').scrollTop;
  const h = [...document.querySelectorAll('h3')].find(e => e.innerText.startsWith('What '));
  const t = document.querySelector('[data-testid=stTabs]');
  return [h.getBoundingClientRect().top + st - 12, t.getBoundingClientRect().bottom + st + 8]; })()"""
HERO = """(() => { const st = document.querySelector('[data-testid=stMain]').scrollTop;
  const b = document.querySelector('.dm-brand'); const t = document.querySelector('[data-testid=stTabs]');
  return [b.getBoundingClientRect().top + st - 12, t.getBoundingClientRect().bottom + st + 8]; })()"""
OVERVIEW = """(() => { const st = document.querySelector('[data-testid=stMain]').scrollTop;
  const b = document.querySelector('.dm-brand');
  const h = [...document.querySelectorAll('h3')].find(e => e.innerText.startsWith('The top 15'));
  return [b.getBoundingClientRect().top + st - 12, h.getBoundingClientRect().top + st - 16]; })()"""
SHOTS = [
    ("app", "/?format=gen9ou&cutoff=1695&pokemon=dragonite&show=moves", HERO),
    ("app_overview", "/format?format=gen9ou&cutoff=1695&month=2026-11", OVERVIEW),
    ("app_items", "/?format=gen9ou&cutoff=1695&pokemon=landorustherian&show=items", CAT),
    ("app_abilities", "/?format=gen9ou&cutoff=1695&pokemon=cinderace&show=abilities", CAT),
    ("app_tera", "/?format=gen9ou&cutoff=1695&pokemon=garchomp&show=tera", CAT),
    ("app_natures", "/?format=gen9ou&cutoff=1695&pokemon=zapdos&show=natures&top=4", CAT),
    ("app_teammates", "/?format=gen9championsvgc2026regmb&cutoff=1630&pokemon=basculegion&show=teammates", CAT),
    ("app_counters", "/?format=gen9ou&cutoff=1695&pokemon=dragonite&show=checks&top=4", CAT),
]


async def main(only):
    proc = subprocess.Popen([CHROME, "--headless=new", "--hide-scrollbars", "--remote-debugging-port=9333",
                             f"--user-data-dir={PROFILE}", "--window-size=1300,2400", "about:blank"])
    try:
        for _ in range(50):
            try:
                tabs = json.load(urllib.request.urlopen("http://127.0.0.1:9333/json"))
                ws_url = next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page")
                break
            except Exception:
                await asyncio.sleep(0.2)
        ws = await websockets.connect(ws_url, max_size=200_000_000)
        n = 0

        async def call(method, **params):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": method, "params": params}))
            while True:
                msg = json.loads(await ws.recv())
                if msg.get("id") == n:
                    return msg.get("result", {})

        await call("Emulation.setDeviceMetricsOverride", width=1300, height=2400, deviceScaleFactor=SCALE, mobile=False)
        for name, path, js in SHOTS:
            if only and name not in only:
                continue
            for _ in range(2):  # second load: fonts are cached before the charts draw
                await call("Page.navigate", url=B + path)
                await asyncio.sleep(12)
            await call("Runtime.evaluate", expression="document.fonts.ready", awaitPromise=True)
            top, bottom = (await call("Runtime.evaluate", expression=js, returnByValue=True))["result"]["value"]
            png = (await call("Page.captureScreenshot", format="png"))["data"]
            im = Image.open(io.BytesIO(base64.b64decode(png))).convert("RGB")
            im = im.crop((0, int(top * SCALE), im.width, int(bottom * SCALE)))
            bbox = ImageChops.difference(im, Image.new("RGB", im.size, "white")).getbbox()
            im = im.crop((max(bbox[0] - 24, 0), 0, min(bbox[2] + 24, im.width), im.height))
            out = os.path.join(DOCS, f"{name}.png")
            im.quantize(256, dither=Image.Dither.NONE).save(out, optimize=True)
            print(name, im.size, os.path.getsize(out) // 1024, "KB", flush=True)
    finally:
        proc.terminate()


asyncio.run(main(sys.argv[1:]))
