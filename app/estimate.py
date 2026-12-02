"""Potatotop paper estimate: predict how a model would run on no-GPU computers WITHOUT downloading it.

Reads the model's public spec sheet on Hugging Face (size + design), then estimates:
  * file size at each compression level
  * which computers it fits on (16 / 32 / 64 / 128 / 256 / 512 GB of memory)
  * how fast it would write on a laptop like the Potatotop one (CPU only)
  * the "squeeze": the least-compressed version that fits this laptop, and how risky that squeeze is

Why speed is predictable: on a CPU, writing each word means reading the model's working weights once
from memory. Potatotop measured that this laptop reads ~27.6 GB/s doing that (calibrated on real runs below).
Mixture-of-experts models only use a few "experts" per word, so they read far less than their full size.

Usage:
  estimate.py <hf repo> [<hf repo> ...]
  estimate.py --check        compare predictions with the models Potatotop actually measured
"""
import os

os.environ.pop("SSLKEYLOGFILE", None)  # some antivirus web-shields set this to a pipe, which crashes Python HTTPS

import json
import re
import statistics
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
TIERS_GB = [16, 32, 64, 128, 256, 512]
OS_RESERVE_GB = 5      # Windows + browser + apps
CTX = 4096             # conversation length assumed for the memory estimate
LAPTOP_GB = 16
# average bits per weight for each compression level (llama.cpp GGUF), smallest last
QUANTS = {"Q8_0": 8.5, "Q6_K": 6.6, "Q5_K_M": 5.7, "Q4_K_M": 4.85, "Q3_K_M": 3.9, "IQ3_XXS": 3.06,
          "Q2_K": 2.96, "IQ2_XXS": 2.06, "IQ1_M": 1.75}
SQUEEZE_RISK = {"Q8_0": "none", "Q6_K": "none", "Q5_K_M": "tiny", "Q4_K_M": "small (Potatotop's normal level)",
                "Q3_K_M": "noticeable", "IQ3_XXS": "clear drop", "Q2_K": "big drop",
                "IQ2_XXS": "severe - often breaks", "IQ1_M": "usually unusable"}

# Models Potatotop really ran: result name -> source repo (for --check)
MEASURED = {"qwen35-2b": "Qwen/Qwen3.5-2B", "qwen35-4b": "Qwen/Qwen3.5-4B", "qwen35-4b-coder": "Qwen/Qwen3.5-4B",
            "minicpm5-2b": "openbmb/MiniCPM5-2B", "gemma4-e4b": "google/gemma-4-E4B-it",
            "dr-tulu2-4b": "allenai/DR-Tulu2-4B", "dr-tulu2-4b-quick": "allenai/DR-Tulu2-4B"}
LAPTOP_READ_GBPS = 27.6  # median from --check (2026-12-02, 5 models, typical error 14%); re-run --check after new measurements


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "potatotop/0.1 (+https://github.com/twaai/potatotop)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def spec(repo):
    info = get(f"https://huggingface.co/api/models/{repo}?expand[]=safetensors")
    total = (info.get("safetensors") or {}).get("total")
    if not total:
        raise ValueError("no public size info (weights not released, or private)")
    cfg = get(f"https://huggingface.co/{repo}/resolve/main/config.json")
    return total, cfg.get("text_config", cfg)


def working_params(total, c):
    """Weights actually read per word. Returns (params, confidence, note)."""
    h, layers = c.get("hidden_size"), c.get("num_hidden_layers")
    vocab = c.get("vocab_size") or 0
    skip, notes, conf = 0, [], "high"
    if not c.get("tie_word_embeddings", False) and h:   # input word table is a lookup, not a full read
        skip += vocab * h
    if c.get("hidden_size_per_layer_input"):              # Gemma "E" models: per-layer lookup tables
        skip += layers * (c.get("vocab_size_per_layer_input") or vocab) * c["hidden_size_per_layer_input"]
        notes.append("per-layer lookup tables not read per word")
    E = c.get("num_experts") or c.get("num_local_experts") or c.get("n_routed_experts")
    if E:
        k, inter = c.get("num_experts_per_tok", 1), c.get("moe_intermediate_size") or c.get("intermediate_size")
        moe_layers = layers - (c.get("first_k_dense_replace") or 0)
        mats = 3  # usual expert = 3 weight blocks (gate/up/down); some designs use 2
        if moe_layers * E * 3 * h * inter > total:
            mats = 2
            notes.append("experts assumed 2-block (3-block maths exceeded the total size)")
        experts = moe_layers * E * mats * h * inter
        skip += experts * (E - k) / E
        notes.append(f"mixture of experts: uses {k} of {E} experts per word")
        # everything else should be roughly attention + word tables + shared parts; a big gap = unknown design
        heads, kvh = c.get("num_attention_heads") or 32, c.get("num_key_value_heads") or 8
        hd = c.get("head_dim") or h // heads
        expected_rest = layers * 2 * h * hd * (heads + kvh) + 2 * vocab * h \
            + layers * 3 * h * (c.get("shared_expert_intermediate_size") or inter * (c.get("n_shared_experts") or 0))
        unexplained = (total - experts) - expected_rest
        if experts > total:
            conf = "low"
            notes.append("expert maths exceeds total size even at 2 blocks - design not recognised")
        elif unexplained > 0.5 * expected_rest + 0.05 * total:
            conf = "low"
            notes.append(f"{unexplained / 1e9:.0f}B weights I can't account for - design not recognised, speed unreliable")
        else:
            conf = "medium"
    active = max(total - skip, total * 0.01)
    return active, conf, notes


def stated_active(repo):
    """Many mixture-of-experts names state the per-word size, e.g. 'Qwen3.5-35B-A3B' -> 3B. Free ground truth."""
    m = re.search(r"-A(\d+(?:\.\d+)?)B\b", repo, re.I)
    return float(m.group(1)) * 1e9 if m else None


def kv_gb(c):
    heads = c.get("num_key_value_heads") or c.get("num_attention_heads") or 8
    hd = c.get("head_dim") or (c.get("hidden_size", 4096) // (c.get("num_attention_heads") or 32))
    return 2 * c.get("num_hidden_layers", 32) * heads * hd * CTX * 2 / 1e9  # f16 cache, upper bound


def estimate(repo):
    total, c = spec(repo)
    active, conf, notes = working_params(total, c)
    named = stated_active(repo)
    if named:
        notes.append(f"name says {named / 1e9:g}B used per word; my maths said {active / 1e9:.1f}B "
                     f"({(active - named) / named:+.0%}) - using the name")
        active, conf = named, "high"
    kv = kv_gb(c)
    file_gb = {q: total * b / 8 / 1e9 for q, b in QUANTS.items()}
    need = {q: gb + kv + 0.5 for q, gb in file_gb.items()}
    tiers = {t: next((q for q in QUANTS if need[q] <= t - OS_RESERVE_GB), None) for t in TIERS_GB}
    squeeze = tiers[LAPTOP_GB]
    q4_read = active * QUANTS["Q4_K_M"] / 8 / 1e9
    return {"repo": repo, "total_b": total / 1e9, "active_b": active / 1e9, "confidence": conf, "notes": notes,
            "q4_file_gb": file_gb["Q4_K_M"], "memory_q4_gb": need["Q4_K_M"], "tiers": tiers,
            "laptop_tok_s_q4": LAPTOP_READ_GBPS / q4_read, "squeeze": squeeze,
            "squeeze_tok_s": LAPTOP_READ_GBPS / (active * QUANTS[squeeze] / 8 / 1e9) if squeeze else None}


def show(e):
    print(f"\n{e['repo']}  -  {e['total_b']:.1f}B total, ~{e['active_b']:.1f}B used per word  (confidence: {e['confidence']})")
    for n in e["notes"]:
        print(f"    note: {n}")
    print(f"    normal laptop copy (Q4_K_M): {e['q4_file_gb']:.1f} GB file, needs ~{e['memory_q4_gb']:.0f} GB memory, "
          f"~{e['laptop_tok_s_q4']:.1f} words*/s on a CPU laptop if it fit")
    fits = "  ".join(f"{t}GB:{e['tiers'][t] or 'no'}" for t in TIERS_GB)
    print(f"    best version that fits each computer:  {fits}")
    if e["squeeze"]:
        print(f"    squeeze onto this 16GB laptop: {e['squeeze']} (quality loss: {SQUEEZE_RISK[e['squeeze']]}), "
              f"~{e['squeeze_tok_s']:.1f} words*/s")
    else:
        print("    squeeze onto this 16GB laptop: impossible even at the most extreme compression")


def check():
    res = json.loads((HERE / "results_scoreboard.json").read_text())
    rows = []
    for name, repo in MEASURED.items():
        if name in res and res[name].get("speed"):
            total, c = spec(repo)
            active, _, _ = working_params(total, c)
            read_gb = active * QUANTS["Q4_K_M"] / 8 / 1e9
            rows.append((name, read_gb, res[name]["speed"]["write_tok_s"]))
    gbps = [r * s for _, r, s in rows]
    print("model               measured  predicted  error   (leave-one-out: each model predicted from the others)")
    errs = []
    for i, (name, read_gb, real) in enumerate(rows):
        bw = statistics.median(g for j, g in enumerate(gbps) if j != i)
        pred = bw / read_gb
        errs.append(abs(pred - real) / real)
        print(f"{name:18s} {real:7.1f}   {pred:7.1f}   {(pred - real) / real:+5.0%}")
    print(f"\nlaptop read speed (median): {statistics.median(gbps):.1f} GB/s;  typical error {statistics.median(errs):.0%}, worst {max(errs):.0%}")


if __name__ == "__main__":
    if "--check" in sys.argv:
        check()
    else:
        for repo in sys.argv[1:]:
            try:
                show(estimate(repo))
            except Exception as ex:
                print(f"\n{repo}: can't estimate - {ex}")
        print("\n  *words = tokens (a token is roughly 3/4 of a word)")
        print("  confidence: high = speed within ~15-20% (checked vs 5 real runs); medium = within ~40% "
              "(expert maths checked vs 3 models that state their size); low = don't trust the speed")
        print("  memory fit and file sizes are reliable in all cases - they come straight from the published size")
