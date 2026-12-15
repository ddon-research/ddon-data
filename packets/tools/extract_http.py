"""Extract complete recorded web conversations, offline, using Wireshark CLI tools."""

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

FIELDS = [
    "frame.number",
    "frame.time_relative",
    "frame.len",
    "tcp.stream",
    "tcp.srcport",
    "tcp.dstport",
    "udp.stream",
    "udp.srcport",
    "udp.dstport",
    "http",
    "http.request.method",
    "http.request.uri",
    "http.host",
    "http.response.code",
    "http.content_type",
    "http.content_length",
    "http.request_in",
    "http.user_agent",
    "http2",
    "http3",
    "tls",
    "tls.handshake.extensions_server_name",
    "tls.handshake.extensions_alpn_str",
    "websocket",
    "quic",
    "http.location",
]
SIGNATURE = r'tcp.payload matches "(?i)^(GET |POST |PUT |HEAD |OPTIONS |PATCH |DELETE |TRACE |CONNECT |HTTP/1[.]|PRI [*] HTTP/2)"'
STREAM_COLUMNS = (
    "capture",
    "class",
    "transport",
    "source_stream",
    "output_stream",
    "first_frame",
    "last_frame",
    "start_s",
    "frames",
    "wire_bytes",
    "host",
    "protocols",
    "requests",
    "responses",
)
EVENT_COLUMNS = (
    "capture",
    "source_stream",
    "frame",
    "time_s",
    "request_frame",
    "method",
    "host",
    "path",
    "agent",
    "status",
    "media_type",
    "content_length",
    "redirect",
)


def run(argv, env):
    result = subprocess.run(argv, env=env, capture_output=True, check=False)
    if result.returncode:
        raise RuntimeError(f"{argv[0]} failed ({result.returncode}): {result.stderr[:300]!r}")
    return result.stdout


def host_label(host):
    host = host.lower().strip().split(":")[0].rstrip(".")
    if not host:
        return ""
    if re.fullmatch(
        r"(?:[a-z0-9-]+\.)*(?:dd-on\.jp|capcom\.com|capcom\.co\.jp|capcom-onlinegames\.jp)", host
    ):
        return host
    return "[other]"


def path_label(host, uri):
    """Keep recognized public paths. Never write arbitrary URLs or query strings."""
    if not uri or host in ("", "[other]"):
        return ""
    try:
        path = urlsplit(uri).path
    except ValueError:
        return "[other]"
    if host == "members.dd-on.jp" and path == "/sp_ingame/campaign/bnr/bnr01.html":
        return path
    if host == "dl.dd-on.jp" and re.fullmatch(
        r"/patch/master/(?:win|ps3|ps4)/(?:[0-9a-fA-F]{8}/)?"
        r"(?:exe_version|versionlist|fulllist|difflist|DDO\.exe|ddo_launcher\.exe)",
        path,
    ):
        return path
    return "/patch/[other]" if path.startswith("/patch/") else "[other]"


def agent_label(agent):
    if re.fullmatch(r"DDON-Viewer-(GAME|LAUNCHER)-WIN-(HD|SD)/[0-9.]+", agent):
        return agent
    if re.fullmatch(r"Capcom Web Client/[0-9.]+ \(generic\)", agent):
        return agent
    return "browser-like" if agent.startswith("Mozilla/") else "other" if agent else ""


def redirect_label(value):
    if not value:
        return ""
    try:
        url = urlsplit(value)
        host = host_label(url.hostname or "")
        path = path_label(host, value)
    except ValueError:
        return "[other]"
    if url.scheme in ("http", "https") and path.startswith("/"):
        return f"{url.scheme}://{host}{path}"
    return "[other]"


def scan(clean, env):
    # Include every TCP/UDP frame for stream counts, including handshakes and retransmissions.
    cmd = ["tshark", "-n", "-r", clean, "-Y", "tcp || udp", "-T", "fields", "-E", "occurrence=f"]
    for field in FIELDS:
        cmd.extend(["-e", field])
    streams, events = {}, []
    for line in run(cmd, env).decode("utf-8", "replace").split("\n"):
        if not line:
            continue
        (
            frame,
            time,
            length,
            tcp,
            ts,
            td,
            udp,
            us,
            ud,
            http,
            method,
            uri,
            host,
            status,
            mime,
            size,
            request,
            agent,
            h2,
            h3,
            tls,
            sni,
            alpn,
            ws,
            quic,
            location,
        ) = line.rstrip("\r").split("\t")
        if not tcp and not udp:
            continue
        transport, idx, ports = ("tcp", int(tcp), (ts, td)) if tcp else ("udp", int(udp), (us, ud))
        key = transport, idx
        if key not in streams:
            streams[key] = {
                "start": time,
                "first": int(frame),
                "count": 0,
                "size": 0,
                "protocols": set(),
                "hosts": set(),
                "requests": 0,
                "responses": 0,
            }
        s = streams[key]
        s["count"] += 1
        s["last"] = int(frame)
        s["size"] += int(length)
        protocols = s["protocols"]
        for field, name in (
            (http, "http"),
            (h2, "http2"),
            (h3, "http3"),
            (ws, "websocket"),
            (tls, "tls"),
            (quic, "quic"),
        ):
            if field:
                protocols.add(name)
        if alpn in ("h2", "http/1.1", "h3"):
            protocols.add("alpn-" + alpn)
        if set(ports) & {"80", "443", "8080", "8443"}:
            protocols.add("web-port")
        for h in (host, sni):
            if h:
                s["hosts"].add(host_label(h))
        if not method and not status:
            continue
        s["requests"] += bool(method)
        s["responses"] += bool(status)
        label = host_label(host)
        media = mime.split(";")[0].strip().lower()
        events.append(
            [
                idx,
                int(frame),
                time,
                request if request.isdigit() else "",
                method if re.fullmatch("[A-Z]{1,12}", method) else "",
                label,
                path_label(label, uri),
                agent_label(agent),
                status if status.isdigit() else "",
                media if re.fullmatch(r"[a-z0-9.+-]+/[a-z0-9.+-]+", media) else "",
                size if size.isdigit() else "",
                redirect_label(location),
            ]
        )
    # Independent check for plaintext on ports that Wireshark hasn't assigned to HTTP.
    sig = run(
        [
            "tshark",
            "-n",
            "-r",
            clean,
            "-Y",
            SIGNATURE + " && !http && !http2",
            "-T",
            "fields",
            "-e",
            "tcp.stream",
            "-E",
            "occurrence=f",
        ],
        env,
    )
    for idx in sig.splitlines():
        if idx.isdigit():
            streams["tcp", int(idx)]["protocols"].add("signature")
    return streams, events


def classify(proto):
    if proto & {"http", "http2", "http3", "websocket"}:
        return "http"
    if "signature" in proto:
        return "possible-http"
    if proto & {"tls", "quic", "web-port"}:
        return "encrypted-or-port"
    return ""


def extract(source, dest, env):
    name = source.name
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        clean = Path(tmp) / "input.pcapng"
        run(
            [
                "editcap",
                "--discard-all-secrets",
                "--discard-capture-comment",
                "--discard-packet-comments",
                source,
                clean,
            ],
            env,
        )
        streams, events = scan(clean, env)
        rows = []
        output = {}
        for group in ("http", "possible-http", "encrypted-or-port"):
            subset = {k: s for k, s in streams.items() if classify(s["protocols"]) == group}
            if not subset:
                continue
            parts = []
            for proto in ("tcp", "udp"):
                ids = sorted(i for transport, i in subset if transport == proto)
                if ids:
                    parts.append(proto + ".stream in {" + ", ".join(map(str, ids)) + "}")
            path = dest / group / name
            run(["tshark", "-n", "-r", clean, "-Y", " || ".join(parts), "-w", path], env)
            counts = Counter()
            for line in run(
                [
                    "tshark",
                    "-n",
                    "-r",
                    path,
                    "-T",
                    "fields",
                    "-e",
                    "tcp.stream",
                    "-e",
                    "udp.stream",
                    "-e",
                    "frame.len",
                    "-E",
                    "occurrence=f",
                ],
                env,
            ).splitlines():
                t, u, _ = line.split(b"\t")
                if t or u:
                    counts["tcp" if t else "udp", int(t or u)] += 1
            next_id = Counter()
            for (proto, idx), s in subset.items():
                new = next_id[proto]
                next_id[proto] += 1
                if counts[proto, new] != s["count"]:
                    raise ValueError(f"{name} {group} {proto} {idx}: frame count mismatch")
                rows.append(
                    [
                        name,
                        group,
                        proto,
                        idx,
                        new,
                        s["first"],
                        s["last"],
                        s["start"],
                        s["count"],
                        s["size"],
                        " ".join(sorted(s["hosts"])),
                        " ".join(sorted(s["protocols"])),
                        s["requests"],
                        s["responses"],
                    ]
                )
            if len(counts) != len(subset):
                raise ValueError(f"{name} {group}: unexpected output stream")
            output[group] = {
                "streams": len(subset),
                "frames": sum(counts.values()),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        record = {
            "capture": name,
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "scanned": len(streams),
            "outputs": output,
        }
        print(name, len(streams), len(rows), len(events), flush=True)
        return rows, [[name, *e] for e in events], record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--jobs", type=int, default=5, choices=range(1, 17))
    args = parser.parse_args()
    files = sorted(args.source.glob("*.pcapng"), key=lambda p: p.name)
    if not files:
        parser.error("no .pcapng captures")
    dest = args.out.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    for group in ("http", "possible-http", "encrypted-or-port"):
        (dest / group).mkdir()
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        env = dict(os.environ, WIRESHARK_CONFIG_DIR=tmp, APPDATA=tmp)
        env.pop("SSLKEYLOGFILE", None)
        version = run(["tshark", "--version"], env).decode().splitlines()[0]
        with ThreadPoolExecutor(args.jobs) as pool:
            result = list(pool.map(lambda p: extract(p, dest, env), files))
    for file, header, idx in [("streams.csv", STREAM_COLUMNS, 0), ("http.csv", EVENT_COLUMNS, 1)]:
        with (dest / file).open("x", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            for item in result:
                writer.writerows(item[idx])
    manifest = {"tshark": version, "captures": [r[2] for r in result]}
    for group in ("http", "possible-http", "encrypted-or-port"):
        if not any((dest / group).iterdir()):
            (dest / group).rmdir()
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("Complete", len(files), "captures", sum(len(r[0]) for r in result), "streams")


if __name__ == "__main__":
    main()
