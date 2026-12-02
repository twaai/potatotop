"""Find a laptop-ready (GGUF, 4-bit) copy of a Hugging Face model: the lab's own, or a trusted community conversion.

Only public Hugging Face API calls; nothing about your PC is sent. "Gated" models (you must accept a licence while
logged in, e.g. Meta's) are skipped unless you set the HF_TOKEN environment variable to your own read token.
"""
import os

os.environ.pop("SSLKEYLOGFILE", None)  # some antivirus web-shields set this to a pipe, which crashes Python HTTPS

import json
import re
import urllib.parse
import urllib.request

TRUSTED = ["ggml-org", "unsloth", "bartowski", "lmstudio-community", "Qwen", "google", "mistralai", "microsoft",
           "meta-llama", "facebook", "ibm-granite", "allenai", "nvidia", "LiquidAI", "HuggingFaceTB", "openbmb"]
QUANT_PREFERENCE = ["Q4_K_M", "Q4_K_S", "IQ4_XS", "Q4_0", "Q5_K_M", "Q3_K_L", "Q3_K_M"]  # 4-bit first: best size/quality
UA = "potatotop/0.1 (+https://github.com/twaai/potatotop)"


def hf_token():
    t = os.environ.get("HF_TOKEN", "").strip()
    return t if t.startswith("hf_") else None


def headers():
    h = {"User-Agent": UA}
    if hf_token():
        h["Authorization"] = "Bearer " + hf_token()
    return h


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers()), timeout=60) as r:
        return json.load(r)


def gated(repo):
    if hf_token():
        return False
    try:
        return bool(get(f"https://huggingface.co/api/models/{repo}").get("gated"))
    except Exception:
        return True


def gguf_files(repo):
    """Single-file GGUFs in a repo with sizes in GB (skips split files and helper files)."""
    try:
        tree = get(f"https://huggingface.co/api/models/{repo}/tree/main")
    except Exception:
        return {}
    return {f["path"]: f.get("size", 0) / 1e9 for f in tree
            if f["path"].lower().endswith(".gguf") and "imatrix" not in f["path"].lower()
            and "mmproj" not in f["path"].lower() and not re.search(r"-\d{5}-of-\d{5}", f["path"])}


def pick_quant(files):
    for q in QUANT_PREFERENCE:
        for path, gb in files.items():
            if q.lower() in path.lower():
                return path, gb
    return None


def find_gguf(repo):
    """Return (gguf_repo, filename, size_gb) or None. Tries the repo itself, then conversions of it."""
    candidates = [repo] if gguf_files(repo) else []
    q = urllib.parse.quote(f"base_model:quantized:{repo}")
    convs = get(f"https://huggingface.co/api/models?filter={q}&sort=downloads&direction=-1&limit=20")
    owners = {c["id"]: c["id"].split("/")[0] for c in convs}
    ranked = sorted(owners, key=lambda r: TRUSTED.index(owners[r]) if owners[r] in TRUSTED else 99)
    candidates += [c for c in ranked if c not in candidates]
    for c in candidates:
        if gated(c):
            continue
        pick = pick_quant(gguf_files(c))
        if pick:
            return c, pick[0], round(pick[1], 2)
    return None
