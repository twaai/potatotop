# 🥔 Potatotop: the best AI for your potato

![No GPU](https://img.shields.io/badge/GPU-not%20needed-success) ![CPU only](https://img.shields.io/badge/runs%20on-CPU%20only-blue) ![Potato friendly](https://img.shields.io/badge/hardware-potato%20friendly-orange) ![MIT](https://img.shields.io/badge/licence-MIT-lightgrey) [![tests](https://github.com/twaai/potatotop/actions/workflows/tests.yml/badge.svg)](https://github.com/twaai/potatotop/actions/workflows/tests.yml)

> **No GPU. CPU only. Built for potato hardware.**
> Which open-weight AI models actually run on an ordinary laptop, how good are they, and are the files safe?

**Website:** [twaai.github.io/potatotop](https://twaai.github.io/potatotop/) · **Scan your models in your browser:** [twaai.github.io/potatotop/scanner.html](https://twaai.github.io/potatotop/scanner.html) · **Whitepaper:** [docs/WHITEPAPER.md](docs/WHITEPAPER.md)

Most AI leaderboards test on data-centre GPUs. Potatotop tests on the kind of computer people actually own, and turns the results into plain answers:

- **Scoreboard:** speed, memory, science, coding and general-text skill, measured on a CPU-only laptop.
- **Paper estimate:** will a model fit 8/16/32/64/128 GB, and how fast will it be, predicted from its public spec sheet without downloading it. Typical error is 14% on real runs.
- **Safety screen:** checks model files for the tricks used by the malicious Hugging Face models of November 2026 (hidden programs appended to the file, poisoned chat templates), plus a known-bad list.
- **My models:** finds models already on your PC (Ollama, LM Studio, Jan, GPT4All, Hugging Face cache) and suggests upgrades, space savings and duplicates to remove.
- **App:** one local page that ranks models for *your* computer, downloads and safety-checks them, checks they really run, and hands off to Ollama.
- **Web scanner:** the safety screen and advice inside a web page that is locked from the internet.

## Scoreboard (Intel i5-12450H laptop, 16 GB, no GPU)

| Model | File | Memory | Science | Coding | Writes |
|---|---|---|---|---|---|
| Qwen3.5 4B | 2.7 GB | 3.1 GB | **90%** | 78% | 8.1 tok/s |
| Gemma 4 E4B | 5.2 GB | 4.9 GB | 85% | **86%** | 9.7 tok/s |
| Qwen3.5 2B | 1.3 GB | 2.0 GB | 71% | 48% | 17.9 tok/s |
| MiniCPM5 2B | 1.6 GB | 2.4 GB | 69% | 66% | **20.8 tok/s** |

All models are 4-bit `Q4_K_M` GGUF files on llama.cpp, 4 threads. Science = 300 ARC-Challenge questions; coding = 50 HumanEval problems, first try, graded by hidden tests. A token is about ¾ of a word. Methods and caveats are in the [whitepaper](docs/WHITEPAPER.md).

## Privacy

- **The app** listens on `127.0.0.1` only and rejects requests that aren't from its own page, including DNS-rebinding tricks.
  - It scans AI-app folders only; Downloads is opt-in, and only `.gguf` files are read there.
  - It sends nothing about your PC anywhere. The internet (Hugging Face) is used for public spec sheets and when you press "Get it".
  - Paths are shown with `~` instead of your user name, and "Remove" goes to the Recycle Bin, after asking.
- **The web scanner** has a `connect-src 'none'` content security policy: the page *cannot* contact a server. Switch Wi-Fi off and it works the same.

## Quick start

```bash
git clone https://github.com/twaai/potatotop && cd potatotop/app
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python get_engine.py              # official llama.cpp CPU build -> app/llama-new/
python potatotop_app.py           # opens http://127.0.0.1:8790   (Windows: run_potatotop.bat)
```

Score a model yourself:

```bash
python get_test_data.py                                   # public test sets, rebuilt byte-for-byte
python scoreboard.py my-model my-model-Q4_K_M.gguf        # file goes in app/models/
python scoreboard.py my-model my-model-Q4_K_M.gguf quick  # 5-minute smoke test
```

Other tools:

```bash
python estimate.py Qwen/Qwen3.8-27B     # will it fit / how fast, without downloading
python estimate.py --check              # how accurate is the estimate on YOUR machine?
python my_models.py [--downloads]       # what's on this PC: safety, upgrades, savings
python model_safety.py some-model.gguf  # safety screen for one file
```

## Repository layout

```
app/   the app, scoreboard, estimate, safety screen, model scanner, setup scripts
web/   the website (GitHub Pages): home page, in-browser scanner, whitepaper
tests/ safety-screen tests (Python + the browser scanner's JavaScript), run on every push
docs/  whitepaper
```

## Help wanted

- **More memory (32–128 GB+), CPU only:** run the scoreboard on models that don't fit 16 GB. This checks the prediction that mixture-of-experts models run well on cheap high-memory PCs.
- **Different potatoes:** AMD, Apple Silicon, older Intel, mini-PCs, Raspberry Pi.
- **Known-bad reports:** add confirmed malicious repos to `app/known_bad.json`, with a source.
- **GPU owners:** help *build* CPU-first models (pruning, distillation). Every result is still scored CPU-only.

Open a pull request with your `results_scoreboard.json` entry and your machine's specs.

## Honest caveats

Results come from one laptop so far. The test sets are subsets of public benchmarks (about ±3–5 points of noise), and the safety screen catches *known* tricks, not everything. Mixture-of-experts speed estimates are about ±40% unless the model's name states its active size. All of this is detailed in the whitepaper.

---

Potatotop is **Onyx Lab** research by **[TWAAI](https://twaaii.com)**, released under the [MIT licence](LICENSE). Model names belong to their makers. Test datasets keep their own licences and are downloaded from their sources, not redistributed. Engine: [llama.cpp](https://github.com/ggml-org/llama.cpp).
