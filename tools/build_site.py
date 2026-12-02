"""Render docs/WHITEPAPER.md into web/whitepaper.html (one source of truth). Needs: pip install markdown

Usage:  python tools/build_site.py
"""
import html
import re
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
md = (ROOT / "docs" / "WHITEPAPER.md").read_text(encoding="utf-8")
body = markdown.markdown(md, extensions=["tables", "fenced_code"])
body = re.sub(r"<table>", '<div class="table-wrap"><table>', body).replace("</table>", "</table></div>")
body = body.replace('href="https://', 'rel="noopener" href="https://')
title = re.search(r"^# (.+)$", md, re.M).group(1)

page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'self'; img-src 'self' data:; script-src 'none'; connect-src 'none'; form-action 'none'; base-uri 'none'">
<meta name="referrer" content="no-referrer">
<title>Potatotop whitepaper: {html.escape(title.split(': ', 1)[-1])}</title>
<meta name="description" content="How Potatotop tests AI models on CPU-only laptops, predicts fit and speed from spec sheets, screens model files for malicious tricks, and keeps your data private. Methods, results and limits.">
<link rel="canonical" href="https://twaai.github.io/potatotop/whitepaper.html">
<link rel="icon" href="favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="style.css">
<meta property="og:type" content="article">
<meta property="og:title" content="Potatotop whitepaper (Onyx Lab, TWAAI)">
<meta property="og:url" content="https://twaai.github.io/potatotop/whitepaper.html">
</head>
<body>
<a class="skip" href="#content">Skip to content</a>
<header class="top">
  <div class="bar">
    <a class="brand" href="./" aria-label="Potatotop home"><img src="favicon.svg" width="40" height="40" alt=""><b>Potatotop</b></a>
    <nav class="main" aria-label="Main">
      <a href="scanner.html">Scan my models</a>
      <a href="whitepaper.html" aria-current="page">Whitepaper</a>
      <a href="https://github.com/twaai/potatotop">GitHub</a>
    </nav>
  </div>
</header>
<main id="content"><article class="paper">
{body}
</article></main>
<footer><div class="bar"><span>Potatotop is <b>Onyx Lab</b> research by <a href="https://twaaii.com">TWAAI</a> · MIT licence</span>
<span><a href="https://github.com/twaai/potatotop/blob/main/docs/WHITEPAPER.md">Source of this page</a></span></div></footer>
</body>
</html>
"""
(ROOT / "web" / "whitepaper.html").write_text(page, encoding="utf-8")
print("web/whitepaper.html written")
