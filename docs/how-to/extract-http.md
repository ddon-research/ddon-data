# Extract web traffic for 03040008

Use this procedure to trace Season 3 PC patch checks and browser requests back to [the original captures](../reference/inputs-and-builds.md#captures). It needs Python 3.14 and Wireshark's `tshark` and `editcap` on PATH. It works offline and needs no session keys.

## Rebuild the indexes

From the repository root in Git Bash, choose two unused output paths. Keep the first outside the checkout because complete conversations can contain private or unrelated traffic.

```bash
python -X utf8 -I -B packets/tools/extract_http.py D:/research/archive/ddpkg D:/research/archive/ddpkg-http --jobs 7
python -X utf8 -I -B packets/tools/decode_http.py D:/research/archive/ddpkg-http packets/http/03040008
```

[The extractor](../../packets/tools/extract_http.py) scans every TCP and UDP stream in each top-level `.pcapng` with an empty Wireshark profile. It strips embedded secrets and comments from working copies. Keep the original files unchanged. The output preserves every recorded frame of each selected stream, including the traffic needed for reassembly.

- `http/` holds conversations Wireshark identifies as HTTP, HTTP/2, HTTP/3 or WebSocket.
- `possible-http/` appears when a plaintext request or status line suggests an additional stream.
- `encrypted-or-port/` holds other TLS, QUIC or common web-port candidates. A server name can identify a host. It cannot establish the URL, page content or calling process.

[The decoder](../../packets/tools/decode_http.py) verifies the capture hashes and TShark version, joins requests and responses by frame and checks every exported body against its expected SHA-256. It publishes only after validation. If a body differs, check the build and capture before adding another catalogue. Keep Season 2 evidence separate.

## Find a request

Start with [the transactions](../../packets/http/03040008/transactions.jsonl). Each line gives the original capture name, request and response frames, relative times and selected fields. A null response means no decoded response was matched. The response body paths are relative to the build directory.

In the 2026-12-15 run of TShark 4.6.10, `stream1-marked.pcapng` contained these two examples.

| Original TCP stream | Stream in the HTTP excerpt | Original frames | Observation |
| --- | --- | --- | --- |
| 19 | 0 | 797, 817 | The patch client fetched `exe_version`. Its body lists launcher 03040002 and game 03040008. |
| 80 | 3 | 75005, 75030 | `DDON-Viewer-GAME-WIN-HD/1.2` requested `/sp_ingame/campaign/bnr/bnr01.html`. The server returned 301 to the same path over HTTPS. |

Use [the stream index](../../packets/http/03040008/03040008-streams.csv) to translate Wireshark stream IDs. Use [the message index](../../packets/http/03040008/03040008-http.csv) for the HTTP/1 request and response frames across all hosts. It omits arbitrary URLs, query strings, cookies and credentials. Only the DDON patch catalogues and the public banner redirect are decoded in detail.

The [manifest](../../packets/http/03040008/manifest.json) records source, producer and output hashes. On 2026-12-15 the scan covered 87 captures and 2,607 streams. It identified 352 HTTP streams and kept 1,427 other candidates separately. The DDON subset had 633 requests, 621 matched responses and 12 requests without a captured response.

## Identify transferred files

The 2026-12-15 run recovered three distinct patch response bodies. Each copy of a given body matched its recorded SHA-256.

| File | Responses | Bytes per response |
| --- | ---: | ---: |
| [exe_version](../../packets/http/03040008/bodies/exe_version) | 282 | 200 |
| [versionlist](../../packets/http/03040008/bodies/versionlist) | 282 | 1,489 |
| [fulllist](../../packets/http/03040008/bodies/fulllist) | 36 | 8,612,653 |

The full list maps 60,279 paths to 101 recovery archives. The catalogues identify files by name, size and digest. No decoded DDON HTTP response contained an archive or executable. All 21 banner redirects had empty bodies.

## Recover public server certificates

Run [the certificate extractor](../../packets/tools/extract_certificates.py) after the HTTP export. Use the same TShark version. Choose an unused destination for a repeat run. The extractor reads the original captures and checks their hashes against the HTTP manifest.

```bash
uv run --no-project --python 3.14 --with cryptography==51.0.1 python -X utf8 -I -B packets/tools/extract_certificates.py D:/research/archive/ddpkg packets/http/03040008/manifest.json packets/http/03040008/certificates
```

In the [handshake index](../../packets/http/03040008/certificates/03040008-handshakes.csv), look up a host and follow the chain ID to the [certificate manifest](../../packets/http/03040008/certificates/manifest.json). Each SHA-256 identifies a DER file in the same folder. Chains start with the server certificate and preserve the order sent. Stream and frame numbers refer to the original capture.

On 2026-12-15, 57 captures yielded 482 certificate messages from four DDON hosts. The startup and opening servers shared a wildcard certificate. The members site had its own certificate. The last observed COMODO image certificate was on 2019-07-31 UTC and the first observed Sectigo image certificate was on 2019-08-01 UTC.

The extractor checks adjacent signatures, the transmitted root self-signature where present, and whether the recorded time falls within each certificate's validity dates. These are historical observations. No certificate is installed or trusted. The public certificates alone cannot decrypt the HTTPS responses.
