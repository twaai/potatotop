"""Potatotop app v0.1 - the best AI for your potato. No GPU, CPU only.

Run:  python potatotop_app.py   (Windows: double-click run_potatotop.bat)   then open http://127.0.0.1:8790
Privacy: listens on 127.0.0.1 only and checks every request comes from this PC's own page. Your PC's details
and your model list never leave the machine. The internet (Hugging Face only) is used just to read public spec
sheets once (then cached) and when you press "Get it". No tracking, no outside fonts or scripts. It:
  * scans your PC (memory, processor, free disk)
  * ranks models for it: Potatotop's measured scores first, spec-sheet estimates for the rest
  * lists the models you already have (Ollama, LM Studio, Downloads...) with upgrade / save-space tips
  * "Get it": finds a laptop-ready copy, downloads it, checks it really runs on THIS PC, keeps it for you
  * adds a model to Ollama in one click; "remove" sends files to the Recycle Bin (never a hard delete)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
try:
    import winreg
except ImportError:  # macOS / Linux
    winreg = None
import platform
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.pop("SSLKEYLOGFILE", None)  # some web-shield software sets this to a pipe and breaks Python HTTPS

import psutil
from send2trash import send2trash

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import estimate      # noqa: E402  Potatotop paper estimate
import my_models     # noqa: E402  scanner
import gguf_finder as bench_bridge  # noqa: E402  finds laptop-ready (GGUF) copies on Hugging Face
import model_safety  # noqa: E402  malicious-model screen (reads files, never runs them)

PORT = 8790
LIB = Path.home() / "Potatotop" / "models"      # where "Get it" keeps models
CACHE = HERE / "potatotop_cache.json"
PY = Path(sys.executable)                         # potatotop-env python (has the newer engine)
OLLAMA = next((p for p in (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
                           Path(shutil.which("ollama") or "")) if p.name and p.exists()), Path("ollama-not-found"))

# Tested models: Potatotop results key -> (display name, maker, Hugging Face repo, what it's good at)
TESTED = {
    "qwen35-4b": ("Qwen3.5 4B", "Qwen", "Qwen/Qwen3.5-4B", "best all-round brain for its size"),
    "gemma4-e4b": ("Gemma 4 E4B", "Google", "google/gemma-4-E4B-it", "the best coder that fits a laptop"),
    "minicpm5-2b": ("MiniCPM5 2B", "OpenBMB", "openbmb/MiniCPM5-2B", "tiny, quick, codes well for its size"),
    "qwen35-2b": ("Qwen3.5 2B", "Qwen", "Qwen/Qwen3.5-2B", "quick chat on very small machines"),
}
# Not tested yet: estimated from their spec sheets
ESTIMATE_ONLY = [
    ("Qwen/Qwen3.5-9B", "Qwen3.5 9B", "Qwen", "bigger brother of the 4B"),
    ("google/gemma-4-12B-it", "Gemma 4 12B", "Google", "bigger Gemma"),
    ("allenai/DR-Tulu2-4B", "DR-Tulu2 4B", "AllenAI", "research-assistant model"),
    ("Qwen/Qwen3.5-35B-A3B", "Qwen3.5 35B-A3B", "Qwen", "big model, only 3B used per word"),
    ("google/gemma-4-26B-A4B-it", "Gemma 4 26B-A4B", "Google", "big Gemma, only 4B used per word"),
    ("internlm/Sage-Med-Preview", "Sage-Med 35B (preview)", "InternLM", "medical questions"),
    ("Qwen/Qwen3.8-27B", "Qwen 3.8 27B", "Qwen", "big-brain answers"),
    ("inclusionAI/Ling-3.2-air", "Ling 3.2 Air", "inclusionAI", "large mixture-of-experts"),
    ("Amazon-FMR/Ergo", "Amazon Ergo", "Amazon", "1.1 trillion parameters"),
]
JOBS = {"all": "All-rounder", "homework": "Homework & questions", "coding": "Coding", "speed": "Fast chat"}

state = {"estimates": {}, "estimating": False, "scan": None, "jobs": {}}
lock = threading.Lock()


# ---------------------------------------------------------------- your potato
def potato():
    cpu = "Unknown processor"
    try:
        if winreg:
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            cpu = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        elif Path("/proc/cpuinfo").exists():
            cpu = next((l.split(":", 1)[1].strip() for l in Path("/proc/cpuinfo").read_text().splitlines()
                        if l.startswith("model name")), cpu)
        else:
            cpu = platform.processor() or cpu
    except OSError:
        pass
    ram = round(psutil.virtual_memory().total / 2**30)
    LIB.mkdir(parents=True, exist_ok=True)
    return {"cpu": re.sub(r"\s+", " ", cpu), "threads": psutil.cpu_count(), "cores": psutil.cpu_count(logical=False),
            "ram_gb": ram, "usable_gb": max(ram - estimate.OS_RESERVE_GB, 1),
            "free_now_gb": round(psutil.virtual_memory().available / 2**30, 1),
            "disk_free_gb": round(shutil.disk_usage(LIB).free / 1e9), "library": my_models.private(LIB),
            "ollama": OLLAMA.exists()}


# ---------------------------------------------------------------- ranking
def load_estimates():
    """Spec-sheet estimates need Hugging Face; cached so the app opens instantly next time."""
    if CACHE.exists():
        state["estimates"] = json.loads(CACHE.read_text())
    missing = [r for r, *_ in ESTIMATE_ONLY if r not in state["estimates"]]
    if not missing:
        return
    state["estimating"] = True
    for repo in missing:
        try:
            e = estimate.estimate(repo)
            state["estimates"][repo] = {"mem_gb": round(e["memory_q4_gb"], 1), "file_gb": round(e["q4_file_gb"], 1),
                                        "speed": round(e["laptop_tok_s_q4"], 1), "confidence": e["confidence"],
                                        "tiers": {str(k): v for k, v in e["tiers"].items()}, "squeeze": e["squeeze"]}
        except Exception as ex:
            state["estimates"][repo] = {"error": str(ex)[:120]}
    CACHE.write_text(json.dumps(state["estimates"], indent=1))
    state["estimating"] = False


def score(m, job):
    if job == "homework":
        return m["science"], f"{m['science']:.0f}%"
    if job == "coding":
        return m["coding"], f"{m['coding']:.0f}%"
    if job == "speed":
        return m["speed"], f"{m['speed']:.0f} words/s"
    s = round(0.4 * m["science"] + 0.4 * m["coding"] + 20 * min(m["speed"] / 15, 1))
    return s, f"{s}/100"


def rank(ram_gb, job):
    usable = max(ram_gb - estimate.OS_RESERVE_GB, 1)
    measured = my_models.tested_models()
    tested, untested, too_big = [], [], []
    for key, (name, maker, repo, good) in TESTED.items():
        t = measured.get(key)
        if not t:
            continue
        m = {"key": key, "name": name, "maker": maker, "repo": repo, "good": good, "measured": True,
             "science": t["science"], "coding": t["coding"], "speed": t["speed"],
             "mem_gb": round(t["mem_gb"], 1), "file_gb": t["file_gb"]}
        (tested if m["mem_gb"] <= usable else too_big).append(m)
    for repo, name, maker, good in ESTIMATE_ONLY:
        e = state["estimates"].get(repo)
        if not e or "error" in e:
            continue
        m = {"key": repo, "name": name, "maker": maker, "repo": repo, "good": good, "measured": False,
             "mem_gb": e["mem_gb"], "file_gb": e["file_gb"], "speed": e["speed"], "confidence": e["confidence"]}
        if m["mem_gb"] <= usable:
            untested.append(m)
        else:
            need = next((t for t in (8, 16, 32, 64, 128, 256, 512, 1024) if m["mem_gb"] <= t - estimate.OS_RESERVE_GB), None)
            m["need"] = f"fits a {need} GB potato" if need else "needs a server"
            m["squeeze"] = e["tiers"].get(str(ram_gb)) if isinstance(e.get("tiers"), dict) else None
            too_big.append(m)
    for m in tested:
        m["score"], m["score_text"] = score(m, job)
    tested.sort(key=lambda m: -m["score"])
    untested.sort(key=lambda m: m["mem_gb"])
    too_big.sort(key=lambda m: m["mem_gb"])
    return {"ram_gb": ram_gb, "usable_gb": usable, "job": job, "job_name": JOBS.get(job, job), "tested": tested,
            "untested": untested, "too_big": too_big, "estimating": state["estimating"]}


# ---------------------------------------------------------------- my models
def scan(include_downloads=False):
    rep = my_models.scan([str(LIB)], round(psutil.virtual_memory().total / 2**30), include_downloads)
    with lock:
        state["scan"] = {m["path"] for m in rep["models"]}
    for m in rep["models"]:
        m["tips"] = [{"kind": k, "text": t} for k, t in m.get("tips", [])]
    return rep


# ---------------------------------------------------------------- get it: find, download, check it runs
RUN_CHECK = r"""
import os, sys, time, ctypes
new = sys.argv[2]
if os.path.isdir(new):
    os.environ["LLAMA_CPP_LIB_PATH"] = new
import llama_cpp
lib = next((os.path.join(new, n) for n in ("ggml.dll", "libggml.so", "libggml.dylib") if os.path.exists(os.path.join(new, n))), None)
if lib:
    ctypes.CDLL(lib).ggml_backend_load_all_from_path(new.encode())
from llama_cpp import Llama
m = Llama(sys.argv[1], n_ctx=2048, n_threads=max(1, os.cpu_count() // 2), verbose=False)
msgs = [{"role": "user", "content": "In two short sentences, what is a potato?"}]
t = time.time(); out = m.create_chat_completion(msgs, max_tokens=80, temperature=0)
n = out["usage"]["completion_tokens"]; dt = time.time() - t
print("REPLY:" + out["choices"][0]["message"]["content"].strip().replace("\n", " ")[:300])
print(f"SPEED:{n / dt:.1f}")
"""


def job_get(jid, repo, name):
    j = state["jobs"][jid]
    def step(s, **kw):
        j.update(step=s, **kw)
    try:
        bad = model_safety.known_bad_hit(repo)
        if bad:
            return step(f"Blocked for your safety: {bad}. Nothing was downloaded.", done=True, ok=False)
        step("Looking for a laptop-ready copy on Hugging Face...")
        found = bench_bridge.find_gguf(repo)
        if not found:
            return step("No laptop-ready copy exists yet. Try again in a day or two.", done=True, ok=False)
        src, fname, gb = found
        bad = model_safety.known_bad_hit(f"{src}/{fname}")
        if bad:
            return step(f"Blocked for your safety: the copy found is {bad}. Nothing was downloaded.", done=True, ok=False)
        p = potato()
        if gb + 5 > p["disk_free_gb"]:
            return step(f"Not enough disk space ({p['disk_free_gb']} GB free, needs {gb} GB + room to spare).", done=True, ok=False)
        dest = LIB / fname
        j.update(source=f"{src}/{fname}", size_gb=gb, path=str(dest), shown_path=my_models.private(dest))
        if not dest.exists():
            url = f"https://huggingface.co/{src}/resolve/main/{urllib.parse.quote(fname)}"
            part = dest.with_suffix(".part")
            req = urllib.request.Request(url, headers=bench_bridge.headers())
            with urllib.request.urlopen(req, timeout=60) as r, part.open("wb") as fh:
                total, done, t0 = int(r.headers.get("Content-Length", 0)) or 1, 0, time.time()
                while chunk := r.read(1 << 20):
                    if j.get("cancel"):
                        fh.close(); part.unlink(missing_ok=True)
                        return step("Cancelled. Nothing was kept.", done=True, ok=False)
                    fh.write(chunk); done += len(chunk)
                    rate = done / max(time.time() - t0, 0.1)
                    step(f"Downloading {done / 1e9:.2f} of {total / 1e9:.2f} GB", progress=round(100 * done / total),
                         eta=round((total - done) / rate))
            part.rename(dest)
        step("Safety check: looking for hidden programs and poisoned chat templates...", progress=100, eta=None)
        sf = model_safety.check_file(dest, name)
        j.update(safety=sf["verdict"], safety_findings=[t for _, t in sf["findings"]])
        if sf["verdict"] == "danger":
            send2trash(str(dest))
            return step("NOT SAFE, so it was never run and has been moved to the Recycle Bin: "
                        + "; ".join(t for l, t in sf["findings"] if l == "danger"), done=True, ok=False)
        step("Checking it really runs on your PC (about a minute)...")
        new = str(HERE / "llama-new")
        pr = subprocess.run([str(PY), "-c", RUN_CHECK, str(dest), new], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=900)
        reply = re.search(r"REPLY:(.*)", pr.stdout)
        speed = re.search(r"SPEED:([\d.]+)", pr.stdout)
        if pr.returncode != 0 or not reply:
            err = (pr.stderr.strip().splitlines() or ["unknown error"])[-1][:200]
            return step(f"Downloaded, but it wouldn't run on this PC: {err}", done=True, ok=False)
        step(f"Ready. Runs on your PC at about {float(speed[1]):.0f} words a second.", done=True, ok=True,
             reply=reply[1], speed=float(speed[1]))
    except Exception as e:
        step(f"Something went wrong: {e}", done=True, ok=False)


def add_to_ollama(path, name):
    if not OLLAMA.exists():
        return {"ok": False, "msg": "Ollama isn't installed. Get it free from ollama.com, then try again."}
    tag = "potatotop-" + re.sub(r"[^a-z0-9.-]+", "-", name.lower()).strip("-")
    mf = LIB / f"{tag}.Modelfile"
    mf.write_text(f'FROM "{path}"\n', encoding="utf-8")
    p = subprocess.run([str(OLLAMA), "create", tag, "-f", str(mf)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=900)
    if p.returncode != 0:
        msg = (p.stderr or p.stdout).strip().splitlines()[-1:] or ["unknown error"]
        hint = " Is the Ollama app running?" if "connect" in msg[0].lower() else ""
        return {"ok": False, "msg": f"Ollama said: {msg[0][:200]}.{hint}"}
    return {"ok": True, "msg": f"Added. In a terminal type:  ollama run {tag}", "tag": tag}


def check_any(text):
    """Paste a Hugging Face link or id -> known-bad check + will-it-run estimate. Downloads nothing."""
    text = re.sub(r"^\s*(https?://)?(www\.)?(huggingface\.co|hf\.co)/", "", text.strip())
    m = re.match(r"([A-Za-z0-9][\w.-]*/[\w.-]+)", text)
    if not m:
        return {"ok": False, "msg": "Paste a Hugging Face model link, like huggingface.co/Qwen/Qwen3.5-4B"}
    repo = m.group(1).rstrip("/.")
    out = {"ok": True, "repo": repo, "bad": model_safety.known_bad_hit(repo)}
    try:
        e = estimate.estimate(repo)
        ram = round(psutil.virtual_memory().total / 2**30)
        out.update(total_b=round(e["total_b"], 1), active_b=round(e["active_b"], 1), confidence=e["confidence"],
                   notes=e["notes"], q4_file_gb=round(e["q4_file_gb"], 1), mem_gb=round(e["memory_q4_gb"], 1),
                   speed=round(e["laptop_tok_s_q4"], 1), tiers={str(k): v for k, v in e["tiers"].items()},
                   yours=ram, fits_yours=e["memory_q4_gb"] <= max(ram - estimate.OS_RESERVE_GB, 1),
                   squeeze=e["tiers"].get(ram) or e["tiers"].get(16))
    except Exception as ex:
        out.update(est_error=f"Couldn't read its spec sheet ({str(ex)[:120]}). It may be private, removed, or "
                             "not released yet.")
    return out


# ---------------------------------------------------------------- web server
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def host_ok(self):
        """Blocks 'DNS rebinding': a website pretending to be this PC to read your data."""
        if self.headers.get("Host") in ALLOWED_HOSTS:
            return True
        self.send({"error": "forbidden"}, 403)
        return False

    def send(self, obj, code=200, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.host_ok():
            return
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        if u.path == "/":
            return self.send((HERE / "potatotop_app.html").read_bytes(), ctype="text/html; charset=utf-8")
        if u.path == "/api/potato":
            return self.send(potato())
        if u.path == "/api/rank":
            return self.send(rank(int(q.get("ram", potato()["ram_gb"])), q.get("job", "all")))
        if u.path == "/api/mymodels":
            return self.send(scan(q.get("downloads") == "1"))
        if u.path == "/api/check":
            return self.send(check_any(q.get("repo", "")))
        if u.path == "/api/job":
            return self.send(state["jobs"].get(q.get("id"), {"error": "no such job"}))
        self.send({"error": "not found"}, 404)

    def do_POST(self):
        if not self.host_ok():
            return
        if self.headers.get("Origin") not in (None, f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
            return self.send({"error": "forbidden"}, 403)  # only this app's own page may press buttons
        n = int(self.headers.get("Content-Length", 0) or 0)
        data = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/api/get":
            jid = str(int(time.time() * 1000))
            state["jobs"][jid] = {"id": jid, "name": data.get("name"), "step": "Starting...", "done": False, "progress": 0}
            threading.Thread(target=job_get, args=(jid, data["repo"], data.get("name", "")), daemon=True).start()
            return self.send({"id": jid})
        if self.path == "/api/cancel":
            state["jobs"].get(data.get("id"), {})["cancel"] = True
            return self.send({"ok": True})
        if self.path == "/api/ollama":
            return self.send(add_to_ollama(data["path"], data.get("name", "model")))
        if self.path == "/api/trash":
            path = data.get("path", "")
            with lock:
                allowed = state["scan"] and path in state["scan"]
            if not allowed or not Path(path).exists():
                return self.send({"ok": False, "msg": "Only models found by the last scan can be removed."})
            send2trash(path)
            return self.send({"ok": True, "msg": "Moved to the Recycle Bin. You can restore it from there."})
        if self.path == "/api/quit":
            self.send({"ok": True})
            threading.Timer(0.5, lambda: os._exit(0)).start()
            return
        self.send({"error": "not found"}, 404)


def say(msg):
    try:  # there is no console when started with pythonw
        print(msg, flush=True)
    except Exception:
        pass


if __name__ == "__main__":
    import webbrowser
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError:  # already running: just show it
        webbrowser.open(f"http://127.0.0.1:{PORT}")
        sys.exit(0)
    threading.Thread(target=load_estimates, daemon=True).start()
    say(f"Potatotop is running: http://127.0.0.1:{PORT}   (use Quit in the page to stop it)")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}")).start()
    srv.serve_forever()
