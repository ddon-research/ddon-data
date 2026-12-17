"""Offline catalogue extraction. Python 3.11+, no network or optional dependencies."""
import argparse
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

LISTS = {
    "GP_GP_SHOP_DISPLAY_GET_LINEUP": ("Items", "offers", "ID"),
    "GACHA_GACHA_LIST": ("GachaList", "lots", "Id"),
    "BOX_GACHA_BOX_GACHA_LIST": ("BoxGachaList", "boxes", "Id"),
    "INFINITY_DELIVERY_GET_CATEGORY_LIST": ("CategoryList", "categories", "EventId"),
}
INFO = "INFINITY_DELIVERY_GET_CATEGORY_INFO"
MATCH = re.compile(r"_S2C_(" + "|".join([*LISTS, INFO]) + r")_RES_")
TOPICS = ("白竜祭", "大口納品", "トレジャーズロット", "ボックストレジャーズロット", "黄金石")


def unpack(value):
    if not isinstance(value, dict):
        return value
    if set(value) == {"length", "value"}:
        return value["value"]
    if set(value) == {"count", "entries"}:
        if len(value["entries"]) != value["count"]:
            raise ValueError("truncated packet list")
        return [unpack(row) for row in value["entries"]]
    return {key: unpack(item) for key, item in value.items()}


def observations(root):
    # Keep variants separately. Never export participant standings or account data.
    seen = defaultdict(lambda: defaultdict(list))
    for file in sorted(root.glob("*/*_S2C_*_RES_*.json")):
        match = MATCH.search(file.name)
        if not match:
            continue
        name = match[1]
        packet = json.loads(file.read_text(encoding="utf-8-sig"))["packet"]
        if packet["Error"] or not packet.get("fits", True):
            raise ValueError(file)
        if name == INFO:
            row = unpack(packet["Info"])
            rows = [{key: row[key] for key in ("Event", "DeliveryItemList",
                    "RequiredPointSuffix", "PointRewardList", "RankingRewardList")}]
            kind = "events"
        else:
            field, kind, key = LISTS[name]
            rows = unpack(packet[field])
        for row in rows:
            ident = row["Event"]["EventId"] if name == INFO else row[key]
            if kind == "boxes":
                for prize in row["BoxGachaSets"]:
                    prize.pop("DrawNum", None)
            encoded = json.dumps(row, ensure_ascii=False, sort_keys=True)
            seen[kind, ident][encoded].append(file.relative_to(root).as_posix())
    for (kind, ident), versions in sorted(seen.items()):
        for encoded, sources in sorted(versions.items()):
            yield dict(kind=kind, id=ident, sources=sources, value=json.loads(encoded))


def pages(root):
    for site, folder in (("shop", "payment/lot"), ("members", "info")):
        base = root / ("ddon-" + site)
        for file in sorted((base / "docs" / folder).rglob("*.mdx")):
            body = file.read_text(encoding="utf-8")
            topics = [topic for topic in TOPICS if topic in body]
            if site == "shop" or topics:
                title = re.search(r"^title: (.+)$", body, re.M)[1].strip('"')
                yield dict(site=site, path=file.relative_to(base).as_posix(), topics=topics,
                           title=title, sha256=hashlib.sha256(body.encode()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[4])
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    packets = list(observations(args.root / "ddon-data/packets/decrypted_json"))
    index = list(pages(args.root))
    if {r["kind"] for r in packets} != {"offers", "boxes", "lots", "events", "categories"} or {
        r["site"] for r in index
    } != {"members", "shop"}:
        parser.error("incomplete inputs, check --root and the decoded packet export")
    args.out.mkdir(exist_ok=True, parents=True)
    for name, rows in (("catalogue", packets), ("pages", index)):
        with (args.out / (name + ".jsonl")).open("w", encoding="utf-8", newline="\n") as out:
            for row in rows:
                print(json.dumps(row, ensure_ascii=False, sort_keys=True), file=out)
        print(name, len(rows))


if __name__ == "__main__":
    main()
