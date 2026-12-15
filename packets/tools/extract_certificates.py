"""Recover public DDON server certificates from the original 03040008 capture set.

Run after decode_http.py. Never load a personal Wireshark profile or export session secrets.
"""

import argparse
import csv
import hashlib
import json
import os
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import cryptography
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.serialization import Encoding

sys.path.insert(0, str(Path(__file__).resolve().parent))
import itertools

import extract_http as web

HOSTS = {"startup-server.dd-on.jp", "opening-server.dd-on.jp", "members.dd-on.jp", "img.dd-on.jp"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_capture(path, digest, env):
    if sha(path.read_bytes()) != digest:
        raise ValueError(f"{path.name}: input hash differs from HTTP export")
    with tempfile.TemporaryDirectory() as work:
        clean = Path(work) / "input.pcapng"
        web.run(
            [
                "editcap",
                "--discard-all-secrets",
                "--discard-capture-comment",
                "--discard-packet-comments",
                path,
                clean,
            ],
            env,
        )
        fields = [
            "frame.number",
            "frame.time_epoch",
            "tcp.stream",
            "tls.handshake.extensions_server_name",
            "tls.handshake.certificate",
        ]
        cmd = [
            "tshark",
            "-n",
            "-r",
            clean,
            "-Y",
            "tls.handshake.extensions_server_name || (tcp.srcport == 443 && tls.handshake.type == 11)",
            "-T",
            "fields",
            "-E",
            "occurrence=a",
        ]
        for field in fields:
            cmd.extend(["-e", field])
        lines = web.run(cmd, env).decode("utf-8").splitlines()
    hosts = {}
    result = []
    for line in lines:
        frame, epoch, stream, sni, certs = line.split("\t")
        if sni:
            hosts[stream] = sni.lower()
        host = hosts.get(stream)
        if host not in HOSTS or not certs:
            continue
        chain = tuple(bytes.fromhex(value) for value in certs.split(","))
        utc = datetime.fromtimestamp(int(epoch.split(".")[0]), UTC)
        result.append((path.name, int(stream), int(frame), utc, host, chain))
    return result


def describe(der):
    cert = x509.load_der_x509_certificate(der)
    if cert.public_bytes(Encoding.DER) != der:
        raise ValueError("certificate did not round-trip")
    try:
        dns = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(
            x509.DNSName
        )
    except x509.ExtensionNotFound:
        dns = []
    return cert, {
        "file": sha(der) + ".der",
        "subject": cert.subject.rfc4514_string(),
        "issuer": cert.issuer.rfc4514_string(),
        "serial_hex": format(cert.serial_number, "x"),
        "not_before": cert.not_valid_before_utc.isoformat(),
        "not_after": cert.not_valid_after_utc.isoformat(),
        "dns_names": dns,
        "ca": cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca,
    }


def export(source, manifest_path, dest):
    evidence = json.loads(manifest_path.read_text(encoding="utf-8"))
    if evidence["build"] != "03040008" or dest.exists():
        raise ValueError("use the 03040008 manifest and an unused output path")
    files = sorted(source.glob("*.pcapng"))
    if {p.name for p in files} != set(evidence["sources"]) or not files:
        raise ValueError("capture list differs from HTTP export")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        env = dict(os.environ, WIRESHARK_CONFIG_DIR=tmp, APPDATA=tmp)
        env.pop("SSLKEYLOGFILE", None)
        if web.run(["tshark", "--version"], env).decode().splitlines()[0] != evidence["tshark"]:
            raise ValueError("TShark version differs from HTTP export")
        out = Path(tmp) / "export"
        out.mkdir()

        def scan(path):
            return read_capture(path, evidence["sources"][path.name], env)

        with ThreadPoolExecutor(6) as pool:
            rows = [row for batch in pool.map(scan, files) for row in batch]
        if not rows:
            raise ValueError("no DDON server certificates found")
        certs = {}
        details = {}
        counts = Counter()
        # Chain order is the order on the wire. Never append an issuer from another connection.
        for _, _, _, utc, host, chain in rows:
            if chain not in counts:
                for der in chain:
                    if der not in certs:
                        cert, detail = describe(der)
                        certs[der] = cert
                        details[sha(der)] = detail
                        (out / detail["file"]).write_bytes(der)
                for child, parent in itertools.pairwise(chain):
                    certs[child].verify_directly_issued_by(certs[parent])
                last = certs[chain[-1]]
                if last.subject == last.issuer:
                    # The historic AddTrust root has an RSA/SHA-1 self-signature.
                    # Verify its archived bytes only. No OS trust settings are involved.
                    if last.signature_algorithm_oid == x509.SignatureAlgorithmOID.RSA_WITH_SHA1:
                        last.public_key().verify(
                            last.signature,
                            last.tbs_certificate_bytes,
                            padding.PKCS1v15(),
                            last.signature_hash_algorithm,
                        )
                    else:
                        last.verify_directly_issued_by(last)
            leaf = details[sha(chain[0])]
            if leaf["ca"] or not {host, "*.dd-on.jp"}.intersection(leaf["dns_names"]):
                raise ValueError(f"unexpected leaf for {host}")
            counts[chain] += 1
        chains = {chain: "chain-" + sha(chain[0])[:12] for chain in counts}
        if len(set(chains.values())) != len(chains):
            raise ValueError("multiple chains share a leaf prefix")
        observations = out / "03040008-handshakes.csv"
        with observations.open("x", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                ["capture", "source_stream", "frame", "utc", "host", "chain", "within_validity_dates"]
            )
            for name, stream, frame, utc, host, chain in rows:
                valid = all(
                    certs[b].not_valid_before_utc <= utc <= certs[b].not_valid_after_utc for b in chain
                )
                writer.writerow([name, stream, frame, utc.isoformat(), host, chains[chain], valid])
        doc = {
            "build": evidence["build"],
            "schema": 1,
            "http_manifest_sha256": sha(manifest_path.read_bytes()),
            "producer_sha256": {p.name: sha(p.read_bytes()) for p in (Path(__file__), Path(web.__file__))},
            "tshark": evidence["tshark"],
            "cryptography": cryptography.__version__,
            "observations_sha256": sha(observations.read_bytes()),
            "hosts": dict(Counter(r[4] for r in rows)),
            "chains": {
                key: {"count": counts[c], "leaf_first_sha256": [sha(b) for b in c]}
                for c, key in chains.items()
            },
            "certificates": details,
        }
        (out / "manifest.json").write_text(
            json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
        out.rename(dest)
        print(
            f"{len(files)} captures, {len(rows)} server certificate messages, {len(chains)} chains, {len(certs)} distinct certificates"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("out", type=Path)
    options = parser.parse_args()
    export(options.source, options.manifest, options.out)
