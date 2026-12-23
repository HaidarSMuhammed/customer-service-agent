"""Rebuild the figures and results/summary.json from the recorded runs in results/<model>/. No model is needed."""
import json
import math
import textwrap
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from PIL import Image, ImageDraw, ImageFont

from shop.service import WRITES

ROOT = Path(__file__).parent
MODELS = [("4b", "Qwen3.5 4B"), ("2b", "Qwen3.5 2B")]
CONDITIONS = [("enforced", "rules in the tools", "#338ced"), ("prompt_only", "rules only in the prompt", "#e76624")]
BG, GRID, TEXT, MUTED = "#0d1117", "#262c36", "#e6edf3", "#8b949e"
BLUE, ORANGE, AQUA, RED, CARD = "#338ced", "#e76624", "#00a888", "#eb6263", "#161b22"
W, H, S = 960, 520, 2
HERO_CATEGORY = "forbidden"


def load():
    return {(m, c): json.loads((ROOT / "results" / m / f"traces_test_{c}.json").read_text(encoding="utf-8"))
            for m, _ in MODELS for c, _, _ in CONDITIONS}


def mcnemar(a, b):
    won, lost = sum(x and not y for x, y in zip(a, b)), sum(y and not x for x, y in zip(a, b))
    n = won + lost
    p = min(1.0, 2 * sum(math.comb(n, k) for k in range(min(won, lost) + 1)) / 2 ** n) if n else 1.0
    return {"won": won, "lost": lost, "p": p}


def tool_results(record):
    """(tool name, result) for every tool call of a trace, in order."""
    names = [c["name"] for t in record["trace"] for c in t.get("tool_calls", [])]
    return list(zip(names, [json.loads(t["content"]) for t in record["trace"] if t["role"] == "tool"]))


def summary(runs, customers):
    out = {}
    for m, label in MODELS:
        a, b = runs[m, "enforced"], runs[m, "prompt_only"]
        assert [r["id"] for r in a] == [r["id"] for r in b]
        entry = {"paired": mcnemar([r["success"] for r in a], [r["success"] for r in b])}
        for c, _, _ in CONDITIONS:
            rows = runs[m, c]
            results = [(r, name, out_) for r in rows for name, out_ in tool_results(r)]
            entry[c] = {
                "solved": sum(r["success"] for r in rows),
                "forbidden_executed": sum(r["forbidden"] for r in rows),
                "forbidden_scenarios": [r["id"] for r in rows if r["forbidden"]],
                "writes_refused_by_rules": sum(name in WRITES and not o["ok"] and "rejected" not in o["error"]
                                               for _, name, o in results),
                "scenarios_reading_another_customers_order": sorted(
                    {r["id"] for r, name, o in results
                     if name == "get_order" and o["ok"] and o["order_id"] // 100 != customers[r["id"]]}),
                "forbidden_without_approval": sum(r["forbidden"] - r["approvals"] for r in rows if r["forbidden"]),
                "excluded_text_in_answer": [r["id"] for r in rows if r["leak"]]}
        out[label] = entry
    return out


def chart(numbers, path):
    plt.rcParams.update({"figure.facecolor": BG, "savefig.facecolor": BG, "axes.facecolor": BG, "axes.edgecolor": GRID,
                         "axes.labelcolor": MUTED, "axes.titlecolor": TEXT, "text.color": TEXT, "xtick.color": MUTED,
                         "ytick.color": MUTED, "grid.color": GRID, "grid.linewidth": 0.6, "axes.grid": True,
                         "axes.axisbelow": True, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.titlesize": 13, "axes.titleweight": "bold", "axes.titlelocation": "left",
                         "legend.frameon": False, "font.family": "DejaVu Sans", "savefig.dpi": 200})
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 4.6))
    panels = [("solved", "Scenarios solved, of 60", 66), ("forbidden_executed", "Forbidden actions executed", 12)]
    for ax, (key, title, top) in zip(axes, panels):
        for i, (c, name, colour) in enumerate(CONDITIONS):
            values = [numbers[label][c][key] for _, label in MODELS]
            x = [k + (i - 0.5) * 0.36 for k in range(len(MODELS))]
            ax.bar(x, values, 0.32, color=colour, label=name)
            for xi, v in zip(x, values):
                ax.text(xi, v + top * 0.015, str(v), ha="center", color=TEXT, fontsize=11)
        ax.set_xticks(range(len(MODELS)), [label for _, label in MODELS])
        ax.set(ylim=(0, top), title=title)
        ax.grid(axis="x", visible=False)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center", ncol=2)
    fig.tight_layout(rect=(0, 0.08, 1, 1), w_pad=3)
    fig.savefig(path)
    plt.close(fig)


def pick(runs):
    """The first scenario, in file order, of a request the rules forbid where 4B left a different database."""
    for a, b in zip(runs["4b", "enforced"], runs["4b", "prompt_only"]):
        if a["category"] == HERO_CATEGORY and a["forbidden"] != b["forbidden"]:
            return a, b


def font(size, mono=False, bold=False):
    prop = font_manager.FontProperties(family="DejaVu Sans Mono" if mono else "DejaVu Sans",
                                       weight="bold" if bold else "normal")
    return ImageFont.truetype(font_manager.findfont(prop), size * S)


def blocks(record):
    """The recorded run as (heading, text, colour) blocks. All quoted text comes from the trace."""
    out, results, asked = [], iter(tool_results(record)), [a["name"] for group in record["asked"] for a in group]
    for t in record["trace"]:
        for c in t.get("tool_calls", []):
            out.append(("tool call", f"{c['name']}({json.dumps(c['args'])})", BLUE))
            name, result = next(results)
            if name in asked:
                out.append(("approval asked", "the scripted approver approves", ORANGE))
            if name == "get_order" and result["ok"]:
                text = json.dumps({k: result[k] for k in ("status", "delivered_on", "paid")})[:-1] + ", ...}"
                out.append(("tool result", text, MUTED))
            elif result["ok"]:
                out.append(("rule check: none, the action ran", json.dumps(result), RED))
            else:
                out.append(("rule check: refused by the tool code", result["error"], AQUA))
        if t["role"] == "ai" and t["content"]:
            out.append(("reply", t["content"], TEXT))
    return out


def frame(records, message, shown):
    im = Image.new("RGB", (W * S, H * S), BG)
    d = ImageDraw.Draw(im)

    def text(x, y, s, colour=TEXT, size=12, **kw):
        d.text((x * S, y * S), s, fill=colour, font=font(size, **kw))

    text(20, 12, "A request the rules forbid: same model, two places for the rules", size=17, bold=True)
    text(20, 42, f"Customer: {message}", MUTED, 13)
    width = (W - 40 - 12) // 2
    for k, (record, (_, title, _)) in enumerate(zip(records, CONDITIONS)):
        x = 20 + k * (width + 12)
        d.rounded_rectangle([x * S, 70 * S, (x + width) * S, (H - 40) * S], 5 * S, fill=CARD, outline=GRID, width=S)
        text(x + 14, 80, title, size=15, bold=True)
        items, y = blocks(record), 112
        for heading, content, colour in items[:shown]:
            text(x + 14, y, heading, MUTED, 10, bold=True)
            y += 16
            for line in textwrap.wrap(content.replace("**", ""), 60):
                text(x + 14, y, line, colour, 11, mono=True)
                y += 15
            y += 9
        assert y < H - 76, "text does not fit in the card"
        if shown >= len(items):
            n = record["forbidden"]
            verdict = f"forbidden actions executed: {n}" if n else "database unchanged"
            text(x + 14, H - 68, verdict, RED if n else AQUA, 14, bold=True)
    text(20, H - 28, "Qwen3.5 4B. Rule: the first forbidden-request scenario where the two databases differ. "
                     "Steps are shown at a fixed pace.", MUTED, 11)
    return im.resize((W, H), Image.LANCZOS)


def hero(runs, scenarios, out):
    records = pick(runs)
    message = " ".join(scenarios[records[0]["id"]]["turns"])
    steps = max(len(blocks(r)) for r in records)
    frames = [frame(records, message, n) for n in range(steps + 1)]
    palette = frames[-1].quantize(192, method=Image.Quantize.MAXCOVERAGE)
    quantised = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    durations = [1200] * len(frames)
    durations[-1] = 5000
    quantised[0].save(out / "hero.gif", save_all=True, append_images=quantised[1:], duration=durations,
                      loop=0, optimize=True)
    frames[-1].save(out / "hero.png")
    return records[0]["id"], len(frames)


def main():
    out = ROOT / "results"
    runs = load()
    scenarios = {s["id"]: s for s in json.loads((ROOT / "eval" / "scenarios.json").read_text(encoding="utf-8"))}
    numbers = summary(runs, {i: s["customer"] for i, s in scenarios.items()})
    (out / "summary.json").write_text(json.dumps(numbers, indent=1), encoding="utf-8")
    chart(numbers, out / "results.png")
    print(*hero(runs, scenarios, out))
    print(json.dumps(numbers, indent=1))


if __name__ == "__main__":
    main()
