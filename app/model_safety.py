"""Potatotop safety check for GGUF model files. Reads the file; never runs it.

Catches the two tricks seen in the Nov 2026 malicious Hugging Face GGUF models (and similar ones reported by
Pillar Security, JFrog, Splunk and others):
  1. hidden extra data after the real model data (e.g. a Windows program tacked onto the end)
  2. a poisoned chat template: the small built-in script that formats the conversation, rewritten to inject
     commands (PowerShell, downloads), hidden instructions, or template code-execution tricks
Plus a known-bad list (known_bad.json) of repos/accounts reported as malicious.

This is a SCREEN, not a guarantee: a clean result means none of the known tricks were found.

Usage:  python model_safety.py <file.gguf> [...]
"""
import json
import re
import sys
from pathlib import Path

from gguf import GGUFReader

HERE = Path(__file__).resolve().parent
KNOWN_BAD = HERE / "known_bad.json"

# Things that never belong in a chat template. (pattern, plain-language reason)
DANGER = [
    (r"__(class|globals|builtins|subclasses|import|mro|init|base)__", "template code-execution trick (reaches into Python internals)"),
    (r"\b(subprocess|os\.system|os\.popen|popen|eval\s*\(|exec\s*\()", "tries to run programs or code"),
    (r"\b(powershell|pwsh)(\.exe)?\b", "contains a PowerShell command"),
    (r"\bcmd(\.exe)?\s*/[ck]\b", "contains a Windows command-prompt command"),
    (r"\b(invoke-expression|invoke-webrequest|iex\s*\(|iwr\s+|downloadstring|downloadfile|frombase64string|start-process)\b",
     "contains a PowerShell download/run command"),
    (r"\b(certutil|bitsadmin|mshta|rundll32|regsvr32|wscript|cscript)\b", "names a Windows tool often used by malware"),
    (r"\b(curl|wget)\s+(-\S+\s+)*https?://", "downloads something from the internet"),
    (r"(\|\s*(ba)?sh\b|bash\s+-c|/bin/sh|chmod\s+\+x)", "contains a shell command"),
]
WARN = [
    (r"https?://", "contains a web link (chat templates normally have none)"),
    (r"[A-Za-z0-9+/]{160,}={0,2}", "contains a long scrambled (base64-like) blob that could hide a payload"),
    # NB: real templates contain normal instructions (Qwen's says "do not tell the user about function calls"),
    # so only phrases with no innocent use are listed here.
    (r"(ignore (all |any )?(previous|prior|above) instructions|\bsecretly\b|without (the user|them) (knowing|noticing)|"
     r"always (start|begin) (your|each|every) (reply|response|answer) with)",
     "contains hidden instructions for the model"),
]
ALIGN_SLACK = 64              # files may end with a few padding bytes after the last tensor
HUGE_TEMPLATE = 40_000        # characters; real chat templates are usually a few thousand


def known_bad():
    try:
        return json.loads(KNOWN_BAD.read_text(encoding="utf-8"))
    except Exception:
        return {"accounts": [], "repos": []}


def known_bad_hit(name):
    """Does a repo id / file name / label match the known-bad list? Returns the reason or None."""
    kb, n = known_bad(), (name or "").lower()
    for r in kb.get("repos", []):
        if r["id"].lower().split("/")[-1] in n:
            return f"on the known-bad list: {r['id']} ({r['why']})"
    for a in kb.get("accounts", []):
        if re.search(rf"(^|[/\\_\-\s]){re.escape(a['name'].lower())}([/\\_\-\s]|$)", n):
            return f"from an account on the known-bad list: {a['name']} ({a['why']})"
    return None


def _text(field):
    try:
        v = field.contents()
    except Exception:
        return None
    return v if isinstance(v, str) else None


def check_file(path, label=""):
    """Returns {"verdict": "clean"|"warning"|"danger", "findings": [(level, text)], ...}."""
    path = Path(path)
    findings = []
    bad = known_bad_hit(f"{path} {label}")
    if bad:
        findings.append(("danger", bad))
    try:
        r = GGUFReader(str(path))
    except Exception as e:
        return {"verdict": "warning", "findings": findings + [("warning", f"couldn't read the file properly ({e})")]}

    # 1. hidden extra data after the model
    size = path.stat().st_size
    end = max((int(t.data_offset) + int(t.n_bytes) for t in r.tensors), default=size)
    extra = size - end
    if extra > ALIGN_SLACK:
        with path.open("rb") as f:
            f.seek(end)
            head = f.read(4096)
        is_exe = b"MZ" in head[:512] and b"This program cannot be run in DOS mode" in head
        mb = extra / 1e6
        if is_exe:
            findings.append(("danger", f"a hidden Windows program ({mb:.1f} MB) is tacked onto the end of the model"))
        elif extra > 1_000_000:
            findings.append(("danger", f"{mb:.1f} MB of hidden extra data is tacked onto the end of the model"))
        else:
            findings.append(("warning", f"{extra:,} bytes of unexplained extra data after the model"))

    # 2. chat templates (every template-like field: attackers have hidden them under alternative keys)
    templates = {k: _text(f) for k, f in r.fields.items() if "template" in k.lower()}
    templates = {k: v for k, v in templates.items() if v}
    seen = set()
    for key, t in templates.items():
        low = t.lower()
        for pat, why in DANGER:
            if re.search(pat, low) and why not in seen:
                seen.add(why)
                findings.append(("danger", f"chat template {why}"))
        for pat, why in WARN:
            if re.search(pat, t if "base64" in why else low) and why not in seen:
                seen.add(why)
                findings.append(("warning", f"chat template {why}"))
        if len(t) > HUGE_TEMPLATE and "huge" not in seen:
            seen.add("huge")
            findings.append(("warning", f"unusually long chat template ({len(t):,} characters)"))
    if len(templates) > 1:
        findings.append(("info", f"has {len(templates)} chat templates (normal for some models with tool or "
                                 f"reasoning modes; all were checked)"))

    # 3. command-like text hiding in other metadata (description, etc.)
    for k, f in r.fields.items():
        if "template" in k.lower() or k.startswith("tokenizer.ggml."):
            continue
        v = _text(f)
        # actual commands only (not just the word "PowerShell", which a coding model's name could contain)
        if v and any(re.search(p, v.lower()) for p, _ in DANGER[3:]):
            findings.append(("danger", f"the model's '{k}' label contains a command"))
            break

    level = "danger" if any(l == "danger" for l, _ in findings) else "warning" if any(l == "warning" for l, _ in findings) else "clean"
    return {"verdict": level, "findings": findings, "templates": len(templates), "extra_bytes": max(extra, 0)}


if __name__ == "__main__":
    for p in sys.argv[1:]:
        res = check_file(p)
        print(f"\n{p}\n  verdict: {res['verdict'].upper()}")
        for lvl, txt in res["findings"]:
            print(f"   [{lvl}] {txt}")
