"""Pinned PS3 offline tools and their address/byte checks for NPJB00627."""

import hashlib
import os
import re
import subprocess as sp
import zipfile
from collections import Counter
from pathlib import Path

INSTALL = Path(
    os.getenv(
        "DDON_PS3_INSTALL_FILES",
        "E:/HackingEmulation/PlayStation 3/PS3 4.75 SDK Offline Installer/InstallFiles",
    )
)
ARCHIVES = {
    "[157]/PS3_Toolchain_411-Win_420_001.zip": (
        "69e2df92acc89c9e10d71319fcece48243b3f5bbd55bc333bb599a3f9014d243",
        ("ppu-lv2-objdump", "ppu-lv2-readelf", "spu-lv2-objdump", "spu-lv2-readelf"),
    ),
    "[156]/SNCPPUToolchainforPlayStation3v470.1.zip": (
        "2eb87b9636011e17a2c14984ef6949b817c9967045bf88816e91c9ab9d1f72f1",
        ("ps3bin",),
    ),
}
PPU = ["-m", "Cell:PPU", "-d", "-z"]
LLVM = ["-d", "-z"]
SNC = ["-de"]
HEADERS = ["-W", "-h", "-S", "-l", "-s", "-r"]
SPU = ["-D", "-z", "-b", "binary", "-m", "spu:256K", "-EB"]
SPU_HEADERS = ["-W", "-h", "-l"]
SDK_LINE = re.compile(rb"(?m)^ *([0-9a-f]+):\t((?:[0-9a-f]{2} ){4})\t(\S+)")
LLVM_LINE = re.compile(rb"(?m)^ *([0-9a-f]+): ((?:[0-9a-f]{2} ){4}) *\t(\S+)")
SN_LINE = re.compile(rb"(?m)^0x([0-9A-F]{8}): ([0-9A-F]{8}) +(\S+)")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check(test, why):
    if not test:
        raise ValueError(why)


def unpack(work):
    """Extract only the five required programs into a private temporary directory."""
    tools = {}
    for rel, (digest, names) in ARCHIVES.items():
        path = INSTALL / rel
        check(sha(path.read_bytes()) == digest, f"unexpected tool archive {path}")
        with zipfile.ZipFile(path) as archive:
            for name in names:
                subdir = "sn" if name == "ps3bin" else name[:3]
                filename = name + ".exe"
                tool = work / filename
                tool.write_bytes(
                    archive.read(f"cell/host-win32/{subdir}/bin/{filename}")
                )
                tools[name] = tool
    return tools


def output(tool, args, path):
    return sp.check_output([tool, *args, path.name], cwd=path.parent).replace(
        b"\r\n", b"\n"
    )


def validate_headers(raw, entry, sections, segments):
    """Read the fields both readelf dialects expose, ignoring differences in flag spelling."""
    match = re.search(rb"Entry point address:\s+(0x\w+)", raw)
    check(match and int(match[1], 16) == entry, "ELF entry mismatch")
    rows = re.findall(
        rb"(?m)^ +\[ *(\d+)\]\s+\S+\s+([0-9a-f]+)\s+([0-9a-f]+)\s+([0-9a-f]+) ", raw
    )
    check(
        [
            (int(i), int(va, 16), int(off, 16), int(size, 16))
            for i, va, off, size in rows
        ]
        == [(i, *s[3:6]) for i, s in enumerate(sections)],
        "section address or extent mismatch",
    )
    ranges = []
    for line in raw.split(b"Program Headers:")[1].splitlines():
        # LLVM also prints hexadecimal segment type IDs for the two OS-specific records.
        fields = re.findall(rb"0x[0-9a-f]+", line)
        if len(fields) >= 6:
            ranges.append(tuple(int(f, 16) for f in fields[-6:-1]))
    check(ranges == [s[2:7] for s in segments], "segment address or extent mismatch")


def review_counts(rows):
    counts = Counter()
    for sdk, sn, llvm in rows:
        x, y, z = sdk.startswith("."), sn == "illegal", llvm == "<unknown>"
        check(x or y or z, "unexpected review row")
        counts["sdk_undecoded"] += x
        counts["sn_undecoded"] += y
        counts["llvm_undecoded"] += z
        counts["all_undecoded"] += x and y and z
        counts["sdk_consensus_over_llvm"] += z and not x and not y and sdk == sn
    return counts


def compare_ppu(data, sections, primary, sn, llvm):
    """Compare every word against its ELF section, preserving disagreements as evidence."""
    counts = Counter()
    review = []
    rows = zip(
        SDK_LINE.finditer(primary),
        SN_LINE.finditer(sn),
        LLVM_LINE.finditer(llvm),
        strict=True,
    )
    for section in sections:
        if not section[2] & 4:
            continue
        for delta in range(0, section[5], 4):
            va = section[3] + delta
            offset = section[4] + delta
            word = data[offset : offset + 4]
            g, s, l = next(rows)
            if not (
                int(g[1], 16) == int(s[1], 16) == int(l[1], 16) == va
                and g[2] == l[2]
                and bytes.fromhex(g[2]) == bytes.fromhex(s[2]) == word
            ):
                raise ValueError(f"PPU address or bytes differ at {va:#x}")
            a, b, c = g[3], s[3], l[3]
            counts["words"] += 1
            if a == b == c:
                counts["identical_mnemonics"] += 1
            if a.startswith(b".") or b == b"illegal" or c == b"<unknown>":
                review.append(
                    (f"0x{va:08x}", word.hex(), a.decode(), b.decode(), c.decode())
                )
    check(next(rows, None) is None, "extra disassembly rows")
    counts.update(review_counts(row[2:] for row in review))
    return counts, review


def verify_listing(lines, va, size, digest):
    """Reconstruct one section or segment from the SDK byte column."""
    check(size % 4 == 0, "partial instruction word")
    buf = bytearray()
    unknown = 0
    for address in range(va, va + size, 4):
        item = next(lines, None)
        if item is None or int(item[1], 16) != address:
            raise ValueError(f"missing address {address:#x}")
        buf.extend(bytes.fromhex(item[2]))
        unknown += item[3].startswith(b".")
    check(sha(buf) == digest, f"listing at {va:#x} differs from ELF")
    return unknown


def spu_listing(tools, work, elf, entry, segments):
    """Disassemble executable PT_LOAD data even when the ELF has no section table."""
    image = work / "spu.elf"
    image.write_bytes(elf)
    listing = bytearray(output(tools["spu-lv2-readelf"], SPU_HEADERS, image))
    match = re.search(rb"Entry point address:\s+(0x\w+)", listing)
    check(match and int(match[1], 16) == entry, "SPU entry mismatch")
    spans = []
    for i, (kind, offset, va, _, size, _, flags, _) in enumerate(segments):
        if kind != 1 or not flags & 1 or not size:
            continue
        text = elf[offset : offset + size]
        path = work / "text.bin"
        path.write_bytes(text)
        raw = output(tools["spu-lv2-objdump"], [*SPU, f"--adjust-vma={va:#x}"], path)
        lines = SDK_LINE.finditer(raw)
        digest = sha(text)
        unknown = verify_listing(lines, va, size, digest)
        check(next(lines, None) is None, "extra SPU rows")
        listing.extend(f"\nPT_LOAD {i}  local VA {va:#x}  bytes {size}\n".encode())
        listing.extend(raw)
        spans.append((i, hex(offset), hex(va), size, unknown, digest))
    check(spans, "no SPU executable segment")
    return listing, spans
