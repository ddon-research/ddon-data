"""Publish the 03040008 HTTP evidence from an extract_http.py archive."""

import argparse
import csv
import hashlib
import json
import os
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract_http as web

# Only these public, byte-verified Season 3 patch catalogues can enter the repository.
CATALOGUES = {
    "/patch/master/win/exe_version": "aa7dd8e9c7ca2f82553e62a68d2c31d2fd73fd0e52c8314db4f493d0e34b648e",
    "/patch/master/win/versionlist": "88f6f38021a847caf64085223d61b4d38042be7bf9e3a706bda07b30c3cfbbd0",
    "/patch/master/win/03040008/fulllist": "0249c84a1390fb28b12f1c160fb0a07831f4e8c67c066ba93a516cede1830ca3",
}
BANNER = "/sp_ingame/campaign/bnr/bnr01.html"
FIELDS = [
    "frame.number",
    "tcp.stream",
    "http.request.method",
    "http.host",
    "http.request.uri",
    "http.request.version",
    "http.user_agent",
    "http.response.code",
    "http.request_in",
    "http.response.version",
    "http.content_length",
    "http.location",
    "http.file_data",
]
BUILD = "03040008"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_csv(path, columns):
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames) != columns:
            raise ValueError(f"{path}: unexpected columns")
        return list(reader)


def decode(archive, record, events, streams, env):
    name = record["capture"]
    if Path(name).name != name or not name.endswith(".pcapng"):
        raise ValueError("invalid capture name")
    for group, output in record["outputs"].items():
        if group not in ("http", "possible-http", "encrypted-or-port"):
            raise ValueError("invalid capture class")
        if sha((archive / group / name).read_bytes()) != output["sha256"]:
            raise ValueError(f"{name}: {group} file changed")
    if not events:
        return [], {}
    source_ids = {s["output_stream"]: s["source_stream"] for s in streams if s["class"] == "http"}
    by_stream = defaultdict(list)
    for event in events:
        by_stream[event["source_stream"]].append(event)
    # Restrict packet payload decoding to streams with recognized DDON hosts.
    selected = {
        id
        for id, src in source_ids.items()
        if any(e["host"] in ("dl.dd-on.jp", "members.dd-on.jp") for e in by_stream[src])
    }
    if not selected:
        return [], {}
    match = "tcp.stream in {" + ", ".join(sorted(selected)) + "} && (http.request || http.response)"
    argv = ["tshark", "-n", "-r", archive / "http" / name, "-Y", match, "-T", "fields"]
    for field in FIELDS:
        argv.extend(["-e", field])
    # Fail on ambiguous pipelining rather than silently dropping a second message.
    rows = web.run(argv, env).splitlines()
    offsets = defaultdict(int)
    transactions = {}
    bodies = {}
    for line in rows:
        values = line.split(b"\t")
        body = values.pop()
        (
            frame,
            stream,
            method,
            host,
            uri,
            request_version,
            agent,
            status,
            req_frame,
            response_version,
            length,
            location,
        ) = [v.decode("utf8", "replace") for v in values]
        source = source_ids[stream]
        event = by_stream[source][offsets[source]]
        offsets[source] += 1
        if status != event["status"] or method != event["method"] or bool(status) == bool(method):
            raise ValueError(f"{name} frame {frame}: HTTP message mismatch")
        if method:
            path = web.path_label(host, uri)
            if (
                method != "GET"
                or (host, path) not in PUBLIC
                or path != event["path"]
                or host != event["host"]
                or web.agent_label(agent) != event["agent"]
            ):
                raise ValueError(f"{name} frame {frame}: unexpected request")
            transactions[frame] = {
                "capture": name,
                "source_stream": int(source),
                "output_stream": int(stream),
                "request": {
                    "frame": int(event["frame"]),
                    "time_s": event["time_s"],
                    "version": request_version,
                    "method": method,
                    "host": host,
                    "path": path,
                    "agent": event["agent"],
                },
                "response": None,
            }
            continue
        tx = transactions[req_frame]
        req = tx["request"]
        if (
            tx["response"] is not None
            or str(req["frame"]) != event["request_frame"]
            or int(source) != tx["source_stream"]
            or length != event["content_length"]
        ):
            raise ValueError(f"{name} frame {frame}: response join failed")
        result = {
            "frame": int(event["frame"]),
            "time_s": event["time_s"],
            "version": response_version,
            "status": int(status),
            "content_length": int(length),
            "content_type": event["media_type"],
        }
        if req["path"] in CATALOGUES:
            payload = bytes.fromhex(body.decode("ascii"))
            digest = sha(payload)
            if status != "200" or len(payload) != int(length) or digest != CATALOGUES[req["path"]]:
                raise ValueError(f"{name} frame {frame}: unexpected catalogue content")
            result["body"] = "bodies/" + req["path"].split("/")[-1]
            result["sha256"] = digest
            bodies.setdefault(result["body"], payload)
        else:
            target = web.redirect_label(location)
            if (
                status != "301"
                or length != "0"
                or body
                or target != event["redirect"]
                or target != "https://members.dd-on.jp" + BANNER
            ):
                raise ValueError(f"{name} frame {frame}: unexpected banner redirect")
            result["location"] = target
        tx["response"] = result
    if any(offsets[source_ids[k]] != len(by_stream[source_ids[k]]) for k in selected):
        raise ValueError(f"{name}: incomplete decoding")
    return list(transactions.values()), bodies


PUBLIC = {("dl.dd-on.jp", p) for p in CATALOGUES} | {("members.dd-on.jp", BANNER)}


def publish(archive, dest):
    if dest.exists():
        raise FileExistsError("choose a new destination")
    manifest = json.loads((archive / "manifest.json").read_text(encoding="utf8"))
    events = defaultdict(list)
    streams = defaultdict(list)
    for e in read_csv(archive / "http.csv", web.EVENT_COLUMNS):
        events[e["capture"]].append(e)
    for s in read_csv(archive / "streams.csv", web.STREAM_COLUMNS):
        streams[s["capture"]].append(s)
    sources = {rec["capture"]: rec["sha256"] for rec in manifest["captures"]}
    if len(sources) != len(manifest["captures"]) or (set(events) | set(streams)) - set(sources):
        raise ValueError("unmatched or duplicate capture names")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        env = dict(os.environ, WIRESHARK_CONFIG_DIR=tmp, APPDATA=tmp)
        env.pop("SSLKEYLOGFILE", None)
        if web.run(["tshark", "--version"], env).decode().splitlines()[0] != manifest["tshark"]:
            raise ValueError("use the same TShark version as the capture export")
        out = Path(tmp) / "data"
        (out / "bodies").mkdir(parents=True)

        def process(rec):
            name = rec["capture"]
            return decode(archive, rec, events.get(name, []), streams.get(name, []), env)

        count = answered = 0
        with (
            ThreadPoolExecutor(4) as pool,
            (out / "transactions.jsonl").open("x", encoding="utf8", newline="\n") as f,
        ):
            for transactions, bodies in pool.map(process, manifest["captures"]):
                for path, payload in bodies.items():
                    if not (out / path).exists():
                        (out / path).write_bytes(payload)
                for tx in transactions:
                    f.write(json.dumps(tx, sort_keys=True) + "\n")
                    count += 1
                    answered += tx["response"] is not None
        for key in ("http", "streams"):
            (out / f"{BUILD}-{key}.csv").write_bytes((archive / f"{key}.csv").read_bytes())
        meta = {
            "schema": 1,
            "build": BUILD,
            "tshark": manifest["tshark"],
            "sources": sources,
            "scanned_streams": sum(r["scanned"] for r in manifest["captures"]),
            "producer_sha256": {p.name: sha(p.read_bytes()) for p in (Path(__file__), Path(web.__file__))},
            "ddon_requests": count,
            "ddon_responses": answered,
            "files": {
                p.relative_to(out).as_posix(): sha(p.read_bytes())
                for p in sorted(out.rglob("*"))
                if p.is_file()
            },
        }
        (out / "manifest.json").write_text(
            json.dumps(meta, sort_keys=True, indent=2) + "\n", encoding="utf8", newline="\n"
        )
        out.rename(dest)
        print(f"{count} DDON requests, {answered} responses, {count - answered} without captured response")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("out", type=Path)
    options = parser.parse_args()
    publish(options.archive, options.out)
