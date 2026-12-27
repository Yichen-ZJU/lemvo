"""Search the bundled case index locally. Uses only the Python standard library."""

import argparse
import csv
from pathlib import Path
import sys
import unicodedata


INDEX = Path(__file__).resolve().parents[1] / "references" / "method-cases.tsv"


def normalize(value):
    return "".join(c for c in unicodedata.normalize("NFKC", value).casefold()
                   if c.isalnum())


def award_kind(name):
    if "Honorable Mention" in name:
        return "mention"
    return {"Best Paper": "best", "Best Student Paper": "student",
            "Outstanding Paper": "outstanding"}.get(name, "")


def choose(rows, args):
    words = [normalize(w) for term in args.words for w in term.split()]
    for row in rows:
        if args.oral and not row["Oral 日程"]:
            continue
        award = award_kind(row["奖项或提名"])
        if args.award and (not award or args.award not in ("any", award)):
            continue
        if args.venue and normalize(args.venue) != normalize(row["会议"].split()[0]):
            continue
        if args.move and args.move != row["设计切入点"]:
            continue
        if args.figure and args.figure != row["首图用途"]:
            continue
        fields = [normalize(v) for v in row.values() if not v.startswith("https://")]
        if all(any(w in f for f in fields) for w in words):
            yield row


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    with INDEX.open(encoding="utf-8-sig", newline="") as tsv:
        rows = list(csv.DictReader(tsv, delimiter="\t"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("words", nargs="*", help="Match all terms, including Chinese topics or paper names")
    parser.add_argument("--venue", help="Conference abbreviation, e.g. CVPR")
    parser.add_argument("--move", choices=sorted({r["设计切入点"] for r in rows}))
    parser.add_argument("--figure", choices=sorted({r["首图用途"] for r in rows}))
    parser.add_argument("--oral", action="store_true", help="Require a recorded Oral page")
    parser.add_argument("--award", choices=["any", "best", "student", "outstanding", "mention"],
                        help="any includes honorable mentions. best means Best Paper only")
    parser.add_argument("--details", action="store_true", help="Include notes and sources")
    parser.add_argument("--limit", type=int, default=6, help="Max records. Use 0 for all")
    args = parser.parse_args()
    if args.limit < 0 or any(not normalize(w) for w in args.words):
        parser.error("Use a nonnegative limit and nonempty search terms.")
    found = list(choose(rows, args))
    print(f"命中 {len(found)} / {len(rows)} 篇，按索引原序")
    for r in found[:args.limit or None]:
        labels = [r["简称"], r["会议"], "Oral" if r["Oral 日程"] else "",
                  r["奖项或提名"], r["设计切入点"], r["首图用途"]]
        print(" · ".join(x for x in labels if x), "｜", r["可问的问题（提炼）"])
        if args.details:
            for key in ("会议题名", "不同的 PDF 题名", "方法逻辑", "图 1 内容", "图 1 所在 PDF 页", "文中证据",
                        "可借之处（解读）", "PDF 页码", "Oral 日程", "奖项依据", "所读 PDF"):
                if r[key]:
                    print("  ", key, "｜", r[key])


if __name__ == "__main__":
    main()
