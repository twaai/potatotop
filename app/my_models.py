"""Potatotop "My models": find the AI models already on this PC, then suggest better picks and space savings.

Looks in: Ollama, LM Studio, Jan, GPT4All, the Hugging Face cache, Potatotop's own models folder
(+ Downloads only if you ask, + any folders you pass). Reads each model file's built-in label (name, original model, compression level),
then compares it with Potatotop's measured scoreboard to say:
  * better pick:  a tested model that fits your memory and scores higher
  * save space:   a smaller compression level with little or no quality loss, or duplicate copies
  * too big:      it needs more memory than you have, so it will crawl
  * uncensored:   flagged as such (Potatotop hasn't measured the "uncensoring tax" yet)

Usage:  python my_models.py [extra folder ...] [--ram 16] [--downloads] [--json]
Privacy: runs only on this PC, sends nothing anywhere, reads only the label at the start of model files.
Downloads is only checked with --downloads (and only files ending in .gguf).
Nothing is deleted or changed: it only reads and suggests.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

import psutil
from gguf import GGUFReader

import model_safety

HERE = Path(__file__).parent
HOME = Path.home()
OS_RESERVE_GB = 5
UNCENSORED_WORDS = ["abliterated", "abliteration", "uncensored", "heretic", "decensored", "unfiltered", "unaligned",
                    "unlocked", "nsfw", "dolphin", "orthogonal"]
# llama.cpp file_type number -> (name, average bits per weight)
FILE_TYPES = {0: ("F32", 32), 1: ("F16", 16), 32: ("BF16", 16), 7: ("Q8_0", 8.5), 18: ("Q6_K", 6.6),
              17: ("Q5_K_M", 5.7), 16: ("Q5_K_S", 5.5), 9: ("Q5_1", 6), 8: ("Q5_0", 5.5), 15: ("Q4_K_M", 4.85),
              14: ("Q4_K_S", 4.6), 3: ("Q4_1", 5), 2: ("Q4_0", 4.5), 30: ("IQ4_XS", 4.3), 25: ("IQ4_NL", 4.5),
              13: ("Q3_K_L", 4.3), 12: ("Q3_K_M", 3.9), 11: ("Q3_K_S", 3.5), 27: ("IQ3_M", 3.7), 26: ("IQ3_S", 3.5),
              22: ("IQ3_XS", 3.3), 23: ("IQ3_XXS", 3.06), 10: ("Q2_K", 2.96), 21: ("Q2_K_S", 2.8), 29: ("IQ2_M", 2.7),
              28: ("IQ2_S", 2.5), 20: ("IQ2_XS", 2.3), 19: ("IQ2_XXS", 2.06), 31: ("IQ1_M", 1.75), 24: ("IQ1_S", 1.56)}
Q4_BITS = 4.85


def places(extra, include_downloads=False):
    p = [("Ollama", HOME / ".ollama/models"), ("LM Studio", HOME / ".lmstudio/models"),
         ("LM Studio", HOME / ".cache/lm-studio/models"), ("Jan", HOME / "AppData/Roaming/Jan/data/models"),
         ("Jan", HOME / "jan/models"), ("GPT4All", HOME / "AppData/Local/nomic.ai/GPT4All"),
         ("Hugging Face cache", HOME / ".cache/huggingface/hub"), ("Potatotop", HERE / "models")]
    if include_downloads:  # opt-in: only ever reads files ending in .gguf there
        p.append(("Downloads", HOME / "Downloads"))
    return p + [("Potatotop library" if "Potatotop" in str(e) else "Your folder", Path(e)) for e in extra]


def find_files(extra, include_downloads=False, looked=None):
    """Yield (app, path, ollama_name). Ollama stores models as unnamed 'blobs' listed in manifest files."""
    seen = set()
    for app, root in places(extra, include_downloads):
        if looked is not None:
            looked.append({"app": app, "folder": private(root), "exists": root.exists()})
        if not root.exists():
            continue
        if app == "Ollama":
            for man in (root / "manifests").rglob("*"):
                if not man.is_file():
                    continue
                try:
                    layers = json.loads(man.read_text(encoding="utf-8")).get("layers", [])
                except Exception:
                    continue
                for l in layers:
                    if l.get("mediaType") == "application/vnd.ollama.image.model":
                        blob = root / "blobs" / l["digest"].replace(":", "-")
                        if blob.exists() and blob not in seen:
                            seen.add(blob)
                            parts = man.relative_to(root / "manifests").parts
                            yield app, blob, f"{parts[-2]}:{parts[-1]}"
            continue
        depth = 3 if app == "Downloads" else 8
        for f in root.rglob("*.gguf"):
            if len(f.relative_to(root).parts) <= depth and f.resolve() not in seen and "mmproj" not in f.name.lower():
                seen.add(f.resolve())
                yield app, f, None


def label(path):
    """Read the model's built-in label without loading it."""
    r = GGUFReader(str(path))
    def field(k):
        f = r.fields.get(k)
        if f is None:
            return None
        try:
            return f.contents()
        except Exception:
            return None
    ft = field("general.file_type")
    qname, bits = FILE_TYPES.get(ft, (None, None))
    if not qname:  # fall back to the file name
        m = re.search(r"(IQ\d_[A-Z]+|Q\d_K_[SML]|Q\d_K|Q\d_\d|BF16|F16|F32)", path.name, re.I)
        qname = m.group(1).upper() if m else "unknown"
        bits = next((b for n, b in FILE_TYPES.values() if n == qname), None)
    return {"name": field("general.name") or path.stem, "basename": field("general.basename") or "",
            "base_model": field("general.base_model.0.name") or "", "size_label": field("general.size_label") or "",
            "arch": field("general.architecture") or "", "quant": qname, "bits": bits}


def private(p):
    """Show paths with ~ instead of the user's home folder, so screenshots don't reveal the user name."""
    s, h = str(p), str(HOME)
    return "~" + s[len(h):] if s.lower().startswith(h.lower()) else s


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def tested_models():
    """Full Potatotop runs only (not quick/smoke runs)."""
    res = json.loads((HERE / "results_scoreboard.json").read_text())
    out = {}
    for k, v in res.items():
        if any(x in k for x in ("quick", "newengine")) or not all(v.get(t) for t in ("science", "coding", "speed")):
            continue
        sci, code, spd = v["science"]["accuracy"] * 100, v["coding"]["accuracy"] * 100, v["speed"]["write_tok_s"]
        out[k] = {"key": k, "file": v.get("file"), "science": sci, "coding": code, "speed": spd, "file_gb": v["size_gb"],
                  "mem_gb": v.get("peak_memory_gb") or v["size_gb"] + 0.6,
                  "score": round(0.4 * sci + 0.4 * code + 20 * min(spd / 15, 1))}
    return out


def match(lab, tested, path):
    for k, t in tested.items():  # exact file Potatotop scored
        if t.get("file") == path.name:
            return k, "exact"
    names = [norm(lab["basename"]), norm(lab["name"]), norm(path.stem)]
    for k in tested:
        if any(n and (n == norm(k) or n.startswith(norm(k))) for n in names):
            return k, "same model"
    for k in tested:  # only the ORIGINAL it was made from matches
        if norm(lab["base_model"]) and norm(lab["base_model"]) == norm(k):
            return k, "original"
    return None, None


def quick_hash(p):
    """Same size + same first/last MB = same file (fast duplicate check without reading GBs)."""
    h = hashlib.sha1(str(p.stat().st_size).encode())
    with p.open("rb") as f:
        h.update(f.read(1 << 20))
        f.seek(max(0, p.stat().st_size - (1 << 20)))
        h.update(f.read(1 << 20))
    return h.hexdigest()


def scan(extra, ram_gb, include_downloads=False):
    usable = max(ram_gb - OS_RESERVE_GB, 1)
    tested = tested_models()
    models, by_hash, looked = [], {}, []
    for app, path, oname in find_files(extra, include_downloads, looked):
        try:
            lab = label(path)
        except Exception as e:
            models.append({"app": app, "path": str(path), "shown_path": private(path), "error": f"couldn't read: {e}"})
            continue
        gb = path.stat().st_size / 1e9
        m = {"app": app, "path": str(path), "shown_path": private(path), "display": oname or lab["name"], **lab, "file_gb": round(gb, 2),
             "mem_gb": round(gb * 1.08 + 0.6, 1),
             "uncensored": any(w in (str(path) + lab["name"] + (oname or "")).lower() for w in UNCENSORED_WORDS),
             "tips": []}
        sf = model_safety.check_file(path, f"{lab['name']} {oname or ''}")
        m["safety"] = sf["verdict"]
        for lvl, txt in sf["findings"]:
            if lvl in ("danger", "warning"):
                m["tips"].append(("danger" if lvl == "danger" else "warn", "Safety: " + txt))
        if sf["verdict"] == "clean":
            m["tips"].append(("safe", "Safety check: none of the known malicious-model tricks found"))
        k, how = match(lab, tested, path)
        if m["uncensored"] and how in ("same model", "original") and k and "abliterat" not in k:
            how = "original"  # an uncensored variant never inherits the original's scores
        m["tested_as"], m["original"] = (k, None) if how in ("exact", "same model") else (None, k)
        by_hash.setdefault(quick_hash(path), []).append(m)
        models.append(m)

    for m in models:
        if "error" in m:
            continue
        t = tested.get(m["tested_as"])
        if t:
            m["tips"].append(("info", f"Potatotop tested this model: science {t['science']:.0f}%, coding {t['coding']:.0f}%, "
                                      f"~{t['speed']:.0f} words/s, potato score {t['score']}/100"))
        if m["original"]:
            o = tested[m["original"]]
            m["tips"].append(("info", f"Made from {o['key']}, which Potatotop tested: potato score {o['score']}/100. "
                                      f"This version itself isn't measured yet"))
        # better pick that fits this computer
        mine = t["score"] if t else None
        cands = [c for c in tested.values() if c["mem_gb"] <= usable and c["key"] != m["tested_as"]
                 and (mine is None or c["score"] > mine)]
        if t and not cands:
            m["tips"].append(("best", "Nice: this is already the best tested pick that fits your PC"))
        if cands:
            c = max(cands, key=lambda c: c["score"])
            delta_mem = m["mem_gb"] - c["mem_gb"]
            if mine is not None:
                m["tips"].append(("better", f"Better pick that fits your PC: {c['key']} (potato score {c['score']} vs {mine}"
                                            + (f", and uses {delta_mem:.1f} GB less memory)" if delta_mem > 0.3 else ")")))
            elif not m["tested_as"] and not m["original"]:
                m["tips"].append(("better", f"Not tested by Potatotop yet. Proven pick for your PC: {c['key']} "
                                            f"(potato score {c['score']}, {c['mem_gb']} GB memory)"))
        # save space with a smaller compression level
        if m["bits"] and m["bits"] > 5.8:
            new_gb = m["file_gb"] * Q4_BITS / m["bits"]
            loss = "almost none" if m["bits"] <= 8.5 else "none you'd notice"
            m["tips"].append(("save", f"Save {m['file_gb'] - new_gb:.1f} GB: the Q4_K_M version is {new_gb:.1f} GB instead of "
                                      f"{m['file_gb']:.1f} GB, quality loss {loss}, and it writes faster on a CPU"))
        if m["bits"] and m["bits"] < 3:
            m["tips"].append(("warn", f"Very squeezed ({m['quant']}, ~{m['bits']} bits): big models survive this better than small ones; "
                                      f"expect noticeably weaker answers"))
        if m["mem_gb"] > usable:
            m["tips"].append(("warn", f"Too big for comfort: needs ~{m['mem_gb']} GB but you have ~{usable} GB free, "
                                      f"so it will be very slow or fail"))
        if m["uncensored"]:
            m["tips"].append(("info", "Uncensored version. Potatotop hasn't measured yet whether uncensoring made it "
                                      "smarter, dumber or the same as the original."))
    dupes = [g for g in by_hash.values() if len(g) > 1]
    for g in dupes:
        for extra_copy in g[1:]:
            extra_copy["tips"].append(("save", f"Duplicate: the same file is also in {g[0]['app']} ({g[0]['shown_path']}). "
                                               f"Deleting this copy saves {extra_copy['file_gb']:.1f} GB"))
    return {"ram_gb": ram_gb, "usable_gb": usable, "models": models, "looked_in": looked,
            "unsafe": sum(1 for m in models if m.get("safety") == "danger"),
            "suspicious": sum(1 for m in models if m.get("safety") == "warning"),
            "total_gb": round(sum(m.get("file_gb", 0) for m in models), 1),
            "can_save_gb": round(sum(float(re.search(r"Save ([\d.]+)", tip).group(1)) if tip.startswith("Save") else
                                     (float(re.search(r"saves ([\d.]+)", tip).group(1)) if "saves" in tip else 0)
                                     for m in models for kind, tip in m.get("tips", []) if kind == "save"), 1)}


def show(rep):
    icon = {"danger": "[DANGER]", "safe": "[SAFE]  ", "best": "[BEST]  ", "better": "[BETTER]", "save": "[SAVE]  ", "warn": "[WARN]  ", "info": "[INFO]  "}
    print(f"\nYour potato: {rep['ram_gb']} GB memory (~{rep['usable_gb']} GB free for AI)")
    print(f"Found {len(rep['models'])} model(s), {rep['total_gb']} GB on disk. Could save about {rep['can_save_gb']} GB.\n")
    for m in rep["models"]:
        if "error" in m:
            print(f"- {m['path']}: {m['error']}\n")
            continue
        tag = "  [uncensored]" if m["uncensored"] else ""
        print(f"- {m['display']}  ({m['app']}){tag}")
        print(f"    {m['size_label'] or '?'} | {m['quant']} | {m['file_gb']} GB file | needs ~{m['mem_gb']} GB memory")
        for kind, tip in m["tips"]:
            print(f"    {icon[kind]} {tip}")
        print()


if __name__ == "__main__":
    args = sys.argv[1:]
    ram = int(float(args[args.index("--ram") + 1])) if "--ram" in args else round(psutil.virtual_memory().total / 2**30)
    folders = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or args[i - 1] != "--ram")]
    rep = scan(folders, ram, include_downloads="--downloads" in args)
    print(json.dumps(rep, indent=1, default=str)) if "--json" in args else show(rep)
