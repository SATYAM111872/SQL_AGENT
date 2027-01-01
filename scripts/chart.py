"""Dependency-free chart of the matched development runs."""

import json
from html import escape
from pathlib import Path


def chart(out):
    entries = json.loads((out / "experiments.json").read_text(encoding="utf8"))
    items = [e for e in entries if e["purpose"] == "development ablation"]
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1040 435" role="img" aria-labelledby="t d">',
        '<title id="t">Development results and costs for five variants</title>',
        '<desc id="d">Three scored development tasks per variant. V1 to V4 tie on grader credit. V1 has the lowest mean latency of those four.</desc>',
        '<rect width="1040" height="435" fill="#f6f8fa" rx="16"/>',
        '<g font-family="Segoe UI,Arial,sans-serif" fill="#172639">',
    ]

    def label(x, y, s, size=16, weight=400, fill="#172639"):
        parts.append(
            f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}">{escape(str(s))}</text>'
        )

    label(32, 42, "Development ablations", 26, 700)
    label(
        32,
        71,
        "Same three scored tasks per variant   /   Gemini 3.1 Flash-Lite   /   Mirrored inputs",
        16,
        400,
        "#475569",
    )
    for x, s in [
        (32, "Policy"),
        (255, "Grader credit"),
        (502, "Mean time"),
        (740, "Calls / task"),
        (878, "Estimated USD"),
    ]:
        label(x, 114, s, 15, 600, "#475569")
    names = ["Direct", "Repository", "Repair", "Verification", "Adaptive"]
    for j, e in enumerate(items):
        m = e["metrics"]
        y = 155 + 51 * j
        if e["variant"] == "v1":
            parts.append(f'<rect x="15" y="{y - 29}" width="1010" height="47" rx="9" fill="#deeee9"/>')
        label(32, y, e["variant"].upper(), 17, 700)
        label(78, y, names[j], 17)
        for x, v, col in [(255, m["accuracy"], "#00796c"), (502, m["mean_seconds"] / 40, "#43679b")]:
            for width, color in [(140, "#dbe3ed"), (140 * v, col)]:
                parts.append(
                    f'<rect x="{x}" y="{y - 13}" width="{width:.1f}" height="14" fill="{color}" rx="3"/>'
                )
        label(405, y, f"{m['correct']}/{m['scored']}")
        label(651, y, f"{m['mean_seconds']:.1f} s")
        label(740, y, f"{m['mean_calls']:.2f}")
        label(878, y, f"{m['estimated_usd']:.6f}")
    label(
        32,
        406,
        "V1 was selected for the held-out run. The small development sample limits inference.",
        15,
        400,
        "#475569",
    )
    parts.append("</g></svg>")
    (out / "comparison.svg").write_text("\n".join(parts) + "\n", encoding="utf8")


if __name__ == "__main__":
    chart(Path("reports"))
