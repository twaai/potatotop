"""Laptop scoreboard: score one downloadable model on the same tests, CPU only, 4 threads, low priority.

Tests: speed (llama-bench), general-text bits per character (llama-perplexity, 40 chunks), science quiz
(ARC-Challenge, 300 questions, letter probabilities), coding (50 HumanEval problems, plain model, no retries,
graded on hidden checks), peak memory. Chat prompts use the model's own built-in chat template.
Resumable: results_scoreboard.json. Usage: scoreboard.py <name> <gguf file in models/>
"""
import ctypes
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import jinja2

# Engine choice: if llama-new/ exists (made by get_engine.py), use that official llama.cpp CPU build; otherwise the
# engine bundled with llama-cpp-python. New model formats (e.g. Qwen 3.5/3.8 files from mid-Nov 2026) need a recent one.
_NEW = Path(__file__).resolve().parent / "llama-new"
USE_NEW_ENGINE = _NEW.exists()  # get_engine.py puts the official llama.cpp CPU build here
if USE_NEW_ENGINE:
    os.environ.setdefault("LLAMA_CPP_LIB_PATH", str(_NEW))
import llama_cpp  # noqa: E402  (must come after LLAMA_CPP_LIB_PATH is set)
if USE_NEW_ENGINE:  # the official build loads its CPU-specific part on request
    _lib = next((_NEW / n for n in ("ggml.dll", "libggml.so", "libggml.dylib") if (_NEW / n).exists()), None)
    if _lib:
        ctypes.CDLL(str(_lib)).ggml_backend_load_all_from_path(str(_NEW).encode())
import numpy as np
import psutil
from llama_cpp import Llama

HERE = Path(__file__).parent
LLAMA, DATA, MODELS = (HERE / "llama-new" if USE_NEW_ENGINE else HERE / "llama"), HERE / "data", HERE / "models"
RESULTS = HERE / "results_scoreboard.json"
THREADS, N_ARC, N_CODE, PPL_CHUNKS, CTX = 4, 300, 50, 40, 512
LETTERS = "ABCDE"
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 10)  # be gentle on the PC

name, fname = sys.argv[1], sys.argv[2]
if len(sys.argv) > 3 and sys.argv[3] == "quick":  # smoke test
    N_ARC, N_CODE, PPL_CHUNKS, name = 20, 3, 5, name + "-quick"
model = MODELS / fname
res = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
r = res.setdefault(name, {"file": fname, "size_gb": round(model.stat().st_size / 1e9, 2)})
r["engine"] = f"llama-cpp-python {llama_cpp.__version__}" + (" + llama.cpp " + "b12927" if USE_NEW_ENGINE else " (bundled)")


def save():
    RESULTS.write_text(json.dumps(res, indent=1))


def tool(exe, *args):
    exe = exe if os.name == "nt" else exe.removesuffix(".exe")
    p = subprocess.run([str(LLAMA / exe), *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", **({"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS} if os.name == "nt" else {}))
    return p.stdout + p.stderr


# 1. speed
if "speed" not in r:
    out = tool("llama-bench.exe", "-m", model, "-t", THREADS, "-p", "256", "-n", "64", "-r", "2")
    pp = re.search(r"pp256\s*\|\s*([\d.]+)", out)
    tg = re.search(r"tg64\s*\|\s*([\d.]+)", out)
    r["speed"] = {"read_tok_s": float(pp[1]), "write_tok_s": float(tg[1])}
    save()
    print(f"  {name}: reads {pp[1]} tok/s, writes {tg[1]} tok/s", flush=True)

llm = Llama(str(model), n_ctx=4096, n_threads=THREADS, n_gpu_layers=0, verbose=False)

# 2. general text, bits per character over the first PPL_CHUNKS*CTX tokens
if "general" not in r:
    text = (DATA / "eval_general.txt").read_text(encoding="utf-8")
    out = tool("llama-perplexity.exe", "-m", model, "-f", DATA / "eval_general.txt", "-c", CTX, "--chunks", PPL_CHUNKS, "-t", THREADS)
    ppl = float(re.search(r"Final estimate: PPL = ([\d.]+)", out)[1])
    toks = llm.tokenize(text.encode("utf-8"), add_bos=False)[: PPL_CHUNKS * CTX]
    chars = len(llm.detokenize(toks).decode("utf-8", errors="ignore"))
    r["general"] = {"bits_per_char": round(math.log2(ppl) * len(toks) / chars, 4), "ppl": ppl}
    save()
    print(f"  {name}: general text {r['general']['bits_per_char']} bits/char", flush=True)

# 3. science quiz
if "science" not in r:
    rows = [x["row"] for f in sorted(DATA.glob("arc_*.json")) for x in json.loads(f.read_text(encoding="utf-8"))["rows"]][:N_ARC]
    letter_ids = {L: {t[0] for s in (L, " " + L) if len(t := llm.tokenize(s.encode(), add_bos=False)) == 1} for L in LETTERS}
    ok, t0 = 0, time.time()
    for row in rows:
        texts, labels = row["choices"]["text"], row["choices"]["label"]
        prompt = ("The following is a multiple choice science question. Reply with the letter of the correct answer.\n\n"
                  f"Question: {row['question']}\n" + "".join(f"{LETTERS[i]}. {t}\n" for i, t in enumerate(texts)) + "Answer:")
        llm.reset()
        llm.eval(llm.tokenize(prompt.encode("utf-8")))
        logits = np.ctypeslib.as_array(llama_cpp.llama_get_logits(llm.ctx), shape=(llm.n_vocab(),)).astype(np.float64)
        p = np.exp(logits - logits.max())
        probs = {L: float(sum(p[i] for i in letter_ids[L])) for L in LETTERS[: len(texts)]}
        ok += max(probs, key=probs.get) == LETTERS[labels.index(row["answerKey"])]
    r["science"] = {"accuracy": round(ok / len(rows), 4), "n": len(rows), "sec_per_q": round((time.time() - t0) / len(rows), 2)}
    save()
    print(f"  {name}: science {ok}/{len(rows)} ({ok / len(rows):.0%}), {r['science']['sec_per_q']}s per question", flush=True)

# 3b. harder biology (MMLU college biology, high-school biology, anatomy), same letter-probability method
if "biology" not in r and list(DATA.glob("bio_*.json")):
    rows = [x["row"] for f in sorted(DATA.glob("bio_*.json")) for x in json.loads(f.read_text(encoding="utf-8")).get("rows", [])]
    letter_ids = {L: {t[0] for s in (L, " " + L) if len(t := llm.tokenize(s.encode(), add_bos=False)) == 1} for L in LETTERS}
    ok, t0, by_subject = 0, time.time(), {}
    for row in rows:
        prompt = ("The following is a multiple choice question about biology. Reply with the letter of the correct answer.\n\n"
                  f"Question: {row['question']}\n" + "".join(f"{LETTERS[i]}. {t}\n" for i, t in enumerate(row["choices"])) + "Answer:")
        llm.reset()
        llm.eval(llm.tokenize(prompt.encode("utf-8")))
        logits = np.ctypeslib.as_array(llama_cpp.llama_get_logits(llm.ctx), shape=(llm.n_vocab(),)).astype(np.float64)
        p = np.exp(logits - logits.max())
        probs = {L: float(sum(p[i] for i in letter_ids[L])) for L in LETTERS[: len(row["choices"])]}
        hit = max(probs, key=probs.get) == LETTERS[row["answer"]]
        ok += hit
        c = by_subject.setdefault(row["subject"], [0, 0]); c[0] += hit; c[1] += 1
    r["biology"] = {"accuracy": round(ok / len(rows), 4), "n": len(rows), "sec_per_q": round((time.time() - t0) / len(rows), 2),
                    "by_subject": {k: round(v[0] / v[1], 3) for k, v in by_subject.items()}}
    save()
    print(f"  {name}: biology {ok}/{len(rows)} ({ok / len(rows):.0%}) " + str(r["biology"]["by_subject"]), flush=True)

# 4. coding, plain model, no retries
if "coding" not in r:
    template = jinja2.Environment().from_string(llm.metadata["tokenizer.chat_template"])
    rows = [x["row"] for f in sorted(DATA.glob("humaneval_*.json"), key=lambda p: int(p.stem.split("_")[1]))
            for x in json.loads(f.read_text(encoding="utf-8"))["rows"]]
    problems = rows[::3][:N_CODE]
    ok, kinds, t0, cut = 0, {}, time.time(), 0
    for p in problems:
        msg = ("Complete this Python function. Reply with only the full function in a ```python code block. "
               "Keep comments short; do not write explanations.\n\n" + p["prompt"])
        prompt = template.render(messages=[{"role": "user", "content": msg}], add_generation_prompt=True,
                                 enable_thinking=False, bos_token="", eos_token="")
        llm.reset()
        out = llm.create_completion(prompt, max_tokens=1200, temperature=0, stop=["<|im_end|>", "<|endoftext|>", "<end_of_turn>", "<|eot_id|>", "</s>"])
        cut += out["choices"][0]["finish_reason"] == "length"
        reply = out["choices"][0]["text"]
        blocks = re.findall(r"```(?:python)?\n(.*?)```", reply, re.S)
        code = blocks[-1] if blocks else reply
        if f"def {p['entry_point']}" not in code:
            code = p["prompt"] + code
        src = code + "\n\n" + p["test"] + f"\n\ncheck({p['entry_point']})\n"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "sol.py").write_text(src, encoding="utf-8")
            try:
                g = subprocess.run([sys.executable, "-I", "sol.py"], cwd=d, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
                err = g.stderr
                verdict = "pass" if g.returncode == 0 else ("will not run" if "SyntaxError" in err or "IndentationError" in err else "wrong answer" if "AssertionError" in err else "crashes")
            except subprocess.TimeoutExpired:
                verdict = "gets stuck"
        ok += verdict == "pass"
        kinds[verdict] = kinds.get(verdict, 0) + 1
    r["coding"] = {"accuracy": round(ok / len(problems), 4), "n": len(problems), "outcomes": kinds, "cut_off": cut,
                   "sec_per_problem": round((time.time() - t0) / len(problems), 1)}
    save()
    print(f"  {name}: coding {ok}/{len(problems)} ({ok / len(problems):.0%}), {r['coding']['sec_per_problem']}s per problem, cut off {cut}", flush=True)

r["peak_memory_gb"] = round(psutil.Process().memory_info().peak_wset / 1e9, 2)
save()
print(f"  {name}: done. peak memory {r['peak_memory_gb']} GB", flush=True)
