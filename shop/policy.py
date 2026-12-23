"""BM25 search over the sections of policy.md."""
import math
import re
from collections import Counter
from pathlib import Path

STOP = set("a an and are as at be by can do for from how i if in is it my of on or our the to we what when with you your".split())


def tokens(text):
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


SECTIONS = [s.strip() for s in (Path(__file__).parent / "policy.md").read_text(encoding="utf-8").split("\n## ")[1:]]
DOCS = [Counter(tokens(s)) for s in SECTIONS]


def search(query, k=2, k1=1.5, b=0.75):
    """The k best matching sections, best first; empty if no word matches."""
    mean = sum(sum(d.values()) for d in DOCS) / len(DOCS)
    scores = [0.0] * len(DOCS)
    for word in set(tokens(query)):
        n = sum(word in d for d in DOCS)
        if not n:
            continue
        idf = math.log(1 + (len(DOCS) - n + 0.5) / (n + 0.5))
        for i, d in enumerate(DOCS):
            scores[i] += idf * d[word] * (k1 + 1) / (d[word] + k1 * (1 - b + b * sum(d.values()) / mean))
    best = sorted(range(len(DOCS)), key=lambda i: -scores[i])[:k]
    return [SECTIONS[i] for i in best if scores[i] > 0]
