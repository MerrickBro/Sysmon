import html
import json
import os
import re
import time
import urllib.parse
import urllib.request

import psutil

from parts import bloat
from parts import services
from parts import startup
from parts.core import IS_WIN, log
from parts.hardware import signature_error
from parts.programs import version_strings

# --== WHAT IS THIS ==--
CACHE = {}
ANSWERS = "https://api.duckduckgo.com/?format=json&no_html=1&skip_disambig=1&q="
SEARCH = "https://duckduckgo.com/?q="
DEMO_TEXT = {
    "sysmain": ("SysMain watches which programs you open most and loads parts of them into memory ahead of time so they start faster. On a PC with an SSD the gain is small.", "learn.microsoft.com"),
    "": ("A program from the list of things that start with Windows.", "en.wikipedia.org"),
}


# --== FROM THIS PC ==--

# -= Running program names that match a set of lower-case exe names =-
def names_of(watch, exes):
    return [n for n in list(getattr(watch, "pids", {}) or {}) if n.lower() in exes]


# -= Maker, file and signature rows for one file path =-
def file_rows(path):
    if not path:
        return []
    strings = version_strings(path, ("CompanyName", "FileDescription"))
    made = strings.get("CompanyName", "")
    if made and IS_WIN and os.path.isfile(path) and signature_error(path) == 0:
        made += " // SIGNED"
    return [["FULL NAME", strings.get("FileDescription", "")], ["MADE BY", made], ["FILE", path]]


# -= First exe path among some pids =-
def path_of(pids):
    for pid in pids:
        try:
            return psutil.Process(pid).exe()
        except (psutil.Error, OSError):
            continue
    return ""


# -= Facts for the card: title, rows, the pids to measure, what to search for =-
def what(kind, key, watch=None, demo=False):
    if kind == "svc":
        e = services.BY_KEY.get(key)
        if not e:
            return {"ok": False, "error": "NOT ON THE LIST"}
        out = {"ok": True, "title": e["label"], "q": f"{e['names'][0]} Windows service", "url": "", "rows": [], "pids": [], "note": ""}
        if demo:
            mb = dict(services.DEMO_RUNNING).get(key)
            out["rows"] = [["FULL NAME", f"{e['names'][0]}"], ["MADE BY", "MICROSOFT CORPORATION // SIGNED"], ["FILE", rf"C:\Windows\System32\{e['names'][0].lower()}.dll"],
                           ["STARTS", "WITH WINDOWS"], ["SERVICES", ", ".join(e["names"]) if len(e["names"]) > 1 else ""]]
            out["demo_mb"] = mb
            return out
        man, live = services.scm(), services.running_pids()
        got = man.config(e["names"][0]) if man else None
        got = got if isinstance(got, dict) else {}
        dll = service_dll(e["names"][0]) or startup.exe_of(got.get("path", ""))
        rows = file_rows(dll)
        if rows:
            rows[0][1] = got.get("display") or rows[0][1]
        smap = services.MAP[0]
        out["rows"] = rows + [["STARTS", services.STARTS.get(got.get("start"), "")], ["SERVICES", ", ".join(e["names"]) if len(e["names"]) > 1 else ""]]
        out["note"] = smap.note(e["names"][0]) if smap else ""
        out["pids"] = sorted({live[n.lower()] for n in e["names"] if n.lower() in live})
        out["shared"] = any(not services.alone(e, p) for p in out["pids"])
        return out
    if kind == "bloat":
        b = bloat.BY_KEY.get(key)
        if not b:
            return {"ok": False, "error": "NOT ON THE LIST"}
        out = {"ok": True, "title": b["label"], "q": f"{b['label'].title()} Windows", "url": b["url"], "rows": [], "pids": [], "note": ""}
        if demo:
            out["rows"] = [["FULL NAME", b["label"].title()], ["MADE BY", "MICROSOFT CORPORATION // SIGNED"], ["FILE", rf"C:\Program Files\WindowsApps\{b['exes'][0]}"]]
            out["demo_mb"] = dict(bloat.DEMO_RUNNING).get(key)
            return out
        names = names_of(watch, set(b["exes"]))
        out["pids"] = [p for n in names for p in watch.pids.get(n, [])]
        out["rows"] = file_rows(path_of(out["pids"]))
        return out
    exe = os.path.basename(str(key or ""))
    if not exe:
        return {"ok": False, "error": "NOT ON THE LIST"}
    item = next((x for x in startup.items(demo=demo).get("items", []) if x["exe"].lower() == exe.lower()), None)
    out = {"ok": True, "title": re.sub(r"\.(exe|lnk)$", "", exe, flags=re.I).upper(), "q": f"what is {exe}", "url": "", "rows": [], "pids": [], "note": ""}
    if item:
        cost = "" if item.get("cpu") is None else f"{item['cpu']:.1f} S CPU // {(item.get('disk') or 0) / 2**20:.1f} MB DISK" + (f" // {item['impact']}" if item.get("impact") else "")
        out["boot"] = cost
        out["q"] = f"what is {item['what'].title()} {exe}" if item.get("what") and item["what"] != out["title"] else out["q"]
    if demo:
        out["rows"] = [["FULL NAME", (item or {}).get("what", out["title"])], ["MADE BY", "EXAMPLE INC. // SIGNED"], ["FILE", rf"C:\Program Files\{out['title'].title()}\{exe}"]]
        out["demo_mb"] = 88
    else:
        names = names_of(watch, {exe.lower()})
        out["pids"] = [p for n in names for p in watch.pids.get(n, [])]
        out["rows"] = file_rows((item or {}).get("path") or path_of(out["pids"]))
    out["rows"].append(["STARTS", "" if not item else "WITH WINDOWS" if item["on"] else "SWITCHED OFF"])
    return out


# -= The DLL a shared-host service runs from =-
def service_dll(name):
    if not IS_WIN:
        return ""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SYSTEM\CurrentControlSet\Services\{name}\Parameters") as h:
            return os.path.expandvars(str(winreg.QueryValueEx(h, "ServiceDll")[0]))
    except OSError:
        return ""


# --== COST RIGHT NOW ==--

# -= Memory, CPU share and disk rate of some pids, measured over a short wait =-
def cost(pids, wait=0.6, demo_mb=None):
    if demo_mb is not None:
        return {"count": 1, "mem": demo_mb * 2**20, "cpu": 0.4, "disk": 12 * 1024}
    def read():
        cpu = io = mem = n = 0
        for pid in pids:
            try:
                p = psutil.Process(pid)
                t, m = p.cpu_times(), p.memory_info()
                cpu += t.user + t.system
                mem += getattr(m, "private", 0) or m.rss
                n += 1
                try:
                    c = p.io_counters()
                    io += c.read_bytes + c.write_bytes
                except (psutil.Error, OSError, AttributeError, NotImplementedError):
                    pass
            except (psutil.Error, OSError):
                continue
        return cpu, io, mem, n, time.time()
    if not pids:
        return {"count": 0}
    a = read()
    time.sleep(wait)
    b = read()
    span = max(b[4] - a[4], 0.05)
    return {"count": b[3], "mem": b[2], "cpu": max(0.0, (b[0] - a[0]) / span / (psutil.cpu_count() or 1) * 100), "disk": max(0, b[1] - a[1]) / span}


# --== FROM THE WEB ==--

# -= Body of one web page as text =-
def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Sysmon", "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=6) as res:
        return res.read(400000).decode("utf-8", "replace")


# -= Plain text, one line, cut at a sentence =-
def tidy(text, limit=520):
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:end + 1] if end > limit // 3 else cut.rsplit(" ", 1)[0] + "..."


# -= The description a page gives of itself =-
def page_summary(page):
    for pat in (r'<meta[^>]+(?:name|property)=["\'](?:description|og:description)["\'][^>]+content=["\']([^"\']{40,})["\']',
                r'<meta[^>]+content=["\']([^"\']{40,})["\'][^>]+(?:name|property)=["\'](?:description|og:description)["\']'):
        hit = re.search(pat, page, re.I)
        if hit:
            return tidy(hit.group(1))
    return ""


# -= A short description and where it came from, cached per question =-
def web_text(q, url="", get=None):
    key = (q, url)
    if key in CACHE:
        return CACHE[key]
    get, text, source = get or fetch, "", ""
    if url:
        try:
            text, source = page_summary(get(url)), urllib.parse.urlparse(url).netloc
        except Exception as err:
            log(f"WHAT IS THIS: {urllib.parse.urlparse(url).netloc}: {err!r}")
    if not text:
        try:
            data = json.loads(get(ANSWERS + urllib.parse.quote(q)))
            text = tidy(data.get("AbstractText") or data.get("Answer") or "")
            source = urllib.parse.urlparse(data.get("AbstractURL") or "").netloc or (data.get("AbstractSource") or "duckduckgo.com").lower()
        except Exception as err:
            log(f"WHAT IS THIS: SEARCH: {err!r}")
    out = {"text": text, "source": re.sub(r"^www\.", "", source) if text else ""}
    if text:
        CACHE[key] = out
    return out


# -= Address the browser button opens =-
def link(card):
    return card.get("url") or SEARCH + urllib.parse.quote(card.get("q", ""))
