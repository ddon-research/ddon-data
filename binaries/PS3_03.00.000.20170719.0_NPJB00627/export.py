# /// script
# requires-python = "==3.14.*"
# dependencies = []
# ///
"""Generate or check the static NPJB00627 evidence set. Inputs stay read-only."""

import argparse
import csv
import json
import os
import re
import shutil
import struct
import subprocess as sp
import sys
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import ppu
import sony
from sony import check, sha

IMAGES = {
    "boot": (
        "ddo_boot_NPDRM.elf",
        "6809bbc1922612fca9bff0fb2ba7a20017b173a850008cb7c7f1ba46a6f4b077",
    ),
    "launcher": (
        "ddo_launcher_NPDRM.elf",
        "1ca30d53c33c54797068f5c93d166d069a5cf95026740eee21043ca7cf1c54ca",
    ),
    "game": (
        "DDO_NPDRM.elf",
        "3bc251b357449a6648ffe7a75a0218fcb15ac75f256a50308c163cc8af38c45f",
    ),
}
LLVM = Path(os.getenv("LLVM_BIN", "C:/msys64/ucrt64/bin"))
SDK = Path(os.getenv("DDON_PS3_SDK", "C:/ps3-sdk-475"))
SOURCE = Path(os.getenv("DDON_PS3_DIR", "D:/research/DDON-binaries/IDA9.5/PS3_DDON"))
OBJDUMP = LLVM / "llvm-objdump.exe"
READELF = LLVM / "llvm-readelf.exe"
GUID = SDK / "host-win32/bin/scan-spu_guid.exe"
ZSTD = [
    "zstd",
    "-q",
    "--ultra",
    "-22",
    "-T8",
    "--jobsize=16M",
    "--zstd=overlapLog=4",
    "--check",
    "-c",
]


def source(image):
    name, digest = IMAGES[image]
    d = (SOURCE / name).read_bytes()
    check(sha(d) == digest, "unexpected input " + name)
    return d


def compress(path, raw):
    with path.open("xb") as fp:
        sp.run(ZSTD, input=raw, stdout=fp, check=True)


def disassemble(folder, image, tools):
    data = source(image)
    path = SOURCE / IMAGES[image][0]
    dest = folder / image
    dest.mkdir(exist_ok=True)
    primary = sony.output(tools["ppu-lv2-objdump"], sony.PPU, path)
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(compress, dest / "ppu.txt.zst", primary)
        sn = sony.output(tools["ps3bin"], sony.SNC, path)
        llvm = sony.output(OBJDUMP, sony.LLVM, path)
        h, sections, _ = hdr(data)
        counts, review = sony.compare_ppu(data, sections, primary, sn, llvm)
        table(dest, "decode-review", "va word sdk sn llvm", review)
        analysis, evidence = ppu.analyze(data, h, sections, review)
        table(
            dest,
            "ppu-data",
            "va word kind gap_start gap_end witness_va site_va related_va",
            (
                (hx(va), f"{word:08x}", kind, *map(hx, rest))
                for va, word, kind, *rest in evidence
            ),
        )
        print(image, dict(counts), flush=True)
        print(image, analysis, flush=True)
        job.result()
    check(sha(primary) == sha(raw_bytes(dest / "ppu.txt.zst")), image)
    return dict(counts, llvm_sha256=sha(llvm), sn_sha256=sha(sn), flow=analysis)


def export_spus(folder, work, tools):
    dest = folder / "spu"
    dest.mkdir()
    programs = list(spus(source("game")))
    images = [p[1] for p in programs]
    check(images == [p[1] for p in spus(source("launcher"))], "SPU inventories differ")
    check(len(set(images)) == len(images) == 34, "unexpected shared SPU set")
    rows = []
    for _, elf, header, segments, _ in programs:
        digest = sha(elf)
        name = digest[:16] + ".txt.zst"
        listing, spans = sony.spu_listing(tools, work, elf, header[4], segments)
        compress(dest / name, listing)
        rows.extend((digest, name, *span) for span in spans)
    table(
        dest,
        "index",
        "elf_sha256 file segment elf_offset local_va size undecoded sha256",
        rows,
    )
    print(len(images), "SPU programs exported", flush=True)


def hdr(d):
    h = struct.unpack_from(">16sHHIQQQIHHHHHH", d)
    sh = [struct.unpack_from(">IIQQQQIIQQ", d, h[6] + 64 * i) for i in range(h[12])]
    ph = [struct.unpack_from(">IIQQQQQQ", d, h[5] + 56 * i) for i in range(h[10])]
    return h, sh, ph


def at(d, s):
    return d[s[4] : s[4] + s[5]] if s[1] != 8 else b""


def be(d, o=0):
    return struct.unpack_from(">I", d, o)[0]


def asciis(d, n=5):
    return re.finditer(rb"[ -~]{%d,}" % n, d)


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
PS4 = REPO / "binaries/PS4_02020005/elf-dumps/symbols/rtti-vtables.derived.txt"
PC = REPO.parent / "ddon-data-s2/client/02030004-v2-classes.tsv"


def hx(v):
    return "" if v is None else f"0x{v:08x}"


def ts(v):
    return v.decode("ascii") if v else ""


def table(folder, name, header, rows):
    data = bytearray(("\t".join(header.split()) + "\n").encode())
    width = len(header.split()) - 1
    for row in rows:
        line = "\t".join(map(str, row))
        check(line.count("\t") == width and "\n" not in line, name)
        data.extend((line + "\n").encode())
    path = folder / (name + ".tsv")
    if len(data) > 65536:
        compress(path.with_suffix(".tsv.zst"), data)
    else:
        path.write_bytes(data)


def branches(d, sh):
    # The four executable sections include the import stubs. Preserve AA and LK.
    for s in sh:
        if not s[2] & 4:
            continue
        for i, (w,) in enumerate(struct.iter_unpack(">I", at(d, s))):
            op = w >> 26
            if op not in (16, 18):
                continue
            va = s[3] + i * 4
            sign = 1 << (15 if op == 16 else 25)
            disp = (w & (sign - 4)) - (w & sign)
            dest = (disp + (0 if w & 2 else va)) & 0xFFFFFFFF
            yield va, dest, "bc" if op == 16 else "b", w >> 1 & 1, w & 1


def strings(d, sh):
    # Keep file and virtual addresses. Skip code and embedded SPU programs.
    for i, s in enumerate(sh):
        if not s[2] & 2 or s[2] & 4 or (i == 14 and len(sh) == 31):
            continue
        buf = at(d, s)
        for m in asciis(buf, 4):
            yield (
                i,
                hx(s[4] + m.start()),
                hx(s[3] + m.start()),
                "ascii",
                m[0].decode("ascii"),
            )
        for m in re.finditer(rb"[\x20-\xff]{4,}(?=\0)", buf):
            if m[0].isascii():
                continue
            try:
                text = m[0].decode("utf-8")
            except UnicodeDecodeError:
                continue
            if text.isprintable() and re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", text):
                yield i, hx(s[4] + m.start()), hx(s[3] + m.start()), "utf8-jp", text


def bulk(folder, image):
    d = source(image)
    h, sh, _ph = hdr(d)
    folder = folder / image
    op = next(s for s in sh if s[3] <= h[4] < s[3] + s[5])
    toc = be(d, h[4] - 65536 + 4)
    descriptors = list(struct.iter_unpack(">II", at(d, op)))
    for code, base in descriptors:
        check(
            base == toc
            and code % 4 == 0
            and any(s[2] & 4 and s[3] <= code < s[3] + s[5] for s in sh),
            "bad descriptor",
        )
    table(
        folder,
        "descriptors",
        "descriptor_va code_va toc",
        ((hx(op[3] + 8 * i), hx(a), hx(t)) for i, (a, t) in enumerate(descriptors)),
    )
    table(folder, "strings", "section file_offset va encoding text", strings(d, sh))
    table(
        folder,
        "branches",
        "source_va target_va opcode absolute link",
        ((hx(src), hx(dst), op, aa, lk) for src, dst, op, aa, lk in branches(d, sh)),
    )


lib = SDK / "target/ppu/lib"


def cstr(d, o):
    return d[o : d.index(b"\0", o)].decode("ascii", "replace")


def imports(d, sh):
    for i in range(0, sh[10][5], 44):
        off = sh[10][4] + i
        size, ver, _attr, fn, var, tls, name, nids, slots = struct.unpack_from(
            ">BxHHHHH4xIII", d, off
        )
        check(size == 44 and var == tls == 0, "unexpected PRX import record")
        module = cstr(d, name - 65536)
        for j in range(fn):
            yield (
                module,
                ver,
                be(d, nids - 65536 + 4 * j),
                slots + 4 * j,
                be(d, slots - 65536 + 4 * j),
            )


def spus(d):
    for m in re.finditer(rb"\x7fELF\x01\x02\x01", d):
        o = m.start()
        h = struct.unpack_from(">16sHHIIIIIHHHHHH", d, o)
        check(h[2] == 23, "unexpected embedded ELF machine")
        ph = [
            struct.unpack_from(">IIIIIIII", d, o + h[5] + i * 32) for i in range(h[10])
        ]
        sh = [
            struct.unpack_from(">IIIIIIIIII", d, o + h[6] + i * 40)
            for i in range(h[12])
        ]
        ln = max(
            [52, h[5] + 32 * h[10], h[6] + 40 * h[12]]
            + [s[4] + s[5] for s in sh if s[1] != 8]
            + [p[1] + p[4] for p in ph]
        )
        check(o + ln <= len(d), "truncated embedded ELF")
        yield o, d[o : o + ln], h, ph, sh


def sdkmap():
    db = defaultdict(set)
    for a in lib.glob("*stub*.a"):
        ar = a.read_bytes()
        check(ar.startswith(b"!<arch>\n"), a)
        pos = 8
        while pos + 60 <= len(ar):
            n = int(ar[pos + 48 : pos + 58])
            obj = ar[pos + 60 : pos + 60 + n]
            pos += 60 + n + (n % 2)
            if obj[:6] != b"\x7fELF\x02\x02":
                continue
            h, s, _p = hdr(obj)
            sn = [cstr(obj, s[h[13]][4] + sec[0]) for sec in s]
            ns = [i for i, name in enumerate(sn) if name.startswith(".rodata.sceFNID")]
            if not ns:
                continue
            ms = [
                name.split(".", 3)[3]
                for name in sn
                if name.startswith(".data.sceFStub.")
            ]
            if len(ms) != 1 or len(ns) != 1 or s[ns[0]][5] != 4:
                continue
            mod = ms[0]
            if ".psp_libgen_markfunc" not in sn:
                continue
            nid = be(obj, s[sn.index(".psp_libgen_markfunc")][4] + 8)
            sy = s[sn.index(".symtab")]
            st = at(obj, s[sy[6]])
            for off, info, vis, idx, val, size in struct.iter_unpack(
                ">IBBHQQ", at(obj, sy)
            ):
                if info == 18 and idx < len(sn) and sn[idx].startswith(".sceStub.text"):
                    db[mod, nid].add((cstr(st, off).lstrip("."), a.name))
    return db


def calls(d, sh, allowed):
    out = defaultdict(list)
    # Relative PowerPC unconditional branch with LK=1.
    for src, dest, op, absolute, link in branches(d, sh):
        if link and not absolute and op == "b" and dest in allowed:
            out[dest].append(src)
    return out


def refs(d, sh, allowed):
    out = defaultdict(list)
    for s in sh[1:4]:
        code = at(d, s)
        for match in re.finditer(rb"(?=[\x30-\x33\x38-\x3b])", code):
            i = match.start()
            if i % 4:
                continue
            low = be(code, i)
            ra = (low >> 16) & 31
            if not ra:
                continue
            if i < 4:
                continue
            hi = be(code, i - 4)
            if (hi & 0xFC1F0000) != 0x3C000000 or (hi >> 21) & 31 != ra:
                continue
            va = ((hi & 65535) << 16) + ((low & 65535) ^ 32768) - 32768
            if va in allowed:
                out[va].append(s[3] + i - 4)
    return out


def recover(d, site):
    """Approximate r3..r9 in the preceding 48 words. Drop facts at unknown instructions."""
    regs = [None] * 32
    for i in range(site - 4 * 48, site, 4):
        w = be(d, i - 65536)
        op = w >> 26
        t = w >> 21 & 31
        a = w >> 16 & 31
        u = w & 65535
        imm = (u ^ 32768) - 32768
        if op in (14, 15, 12, 13):
            base = 0 if a == 0 and op in (14, 15) else regs[a]
            regs[t] = (
                None
                if base is None
                else (base + (imm << (16 if op == 15 else 0))) & 0xFFFFFFFF
            )
        elif op in (24, 25):
            regs[a] = (
                None if regs[t] is None else regs[t] | (u << (16 if op == 25 else 0))
            )
        elif op in (32, 34, 40, 42, 58):
            regs[t] = None
        elif op in (36, 38, 44, 52, 54) or (op == 62 and w & 3 == 0) or op in (10, 11):
            pass
        elif op == 31 and (w >> 1) & 1023 == 339:
            regs[t] = None
        elif op == 31 and (w >> 1) & 1023 == 444 and (w >> 11) & 31 == t:
            regs[a] = regs[t]
        elif op == 18 and w & 1:
            regs[:13] = [None] * 13
        else:
            regs = [None] * 32
    return regs[3:10]


def dti(d, sh, sites):
    ss = stringmap(d, sh)
    idx = {a: k for k, ad in ss.items() for a in ad}
    for site in sites:
        args = recover(d, site)
        nm = idx.get(args[1])
        if nm is None and args[1] and sh[12][3] <= args[1] < sh[12][3] + sh[12][5]:
            raw = d[args[1] - 65536 : args[1] - 65536 + 180].split(b"\0")[0]
            if re.fullmatch(rb"[A-Za-z_][A-Za-z_0-9:<>., *-]*", raw):
                nm = raw
        yield site, nm, args


def stringmap(d, sh):
    out = defaultdict(list)
    for m in asciis(at(d, sh[12]), 3):
        out[m.group()].append(sh[12][3] + m.start())
    return out


def compare_names():
    vtables = defaultdict(list)
    for row in PS4.read_bytes().splitlines():
        fields = row.split()
        if len(fields) < 8 or not fields[-1].startswith(b"_ZTV"):
            continue
        x = fields[-1][4:]
        nested = x.startswith(b"N")
        x = x[1:] if nested else x
        parts = []
        while mm := re.match(rb"\d+", x):
            start = mm.end()
            end = start + int(mm.group())
            parts.append(x[start:end])
            x = x[end:]
        if x == (b"E" if nested else b"") and parts:
            vtables[b"::".join(parts)].append(int(fields[1], 16))
    pcmap = {}
    for line in PC.read_bytes().splitlines()[1:]:
        name, extension, *_ = line.split(b"\t")
        pcmap[name.replace(b"-", b"::")] = ts(extension)
    return pcmap, vtables


def hxs(seq):
    return " ".join(map(hx, seq))


def registration_rows(d, sh, sites):
    # A tail of identical six-instruction wrappers forwards the name from its sole caller.
    ws = {
        a - 24
        for a in sites
        if d[a - 65536 - 24 : a - 65536]
        == bytes.fromhex("f821ff81 7c0802a6 f8010090 fbe10078 607f0000 39200000")
    }
    secondary = calls(d, sh, ws) if ws else {}
    check(
        set(secondary) == ws and all(len(v) == 1 for v in secondary.values()),
        "ambiguous wrappers",
    )
    via = {v[0]: k for k, v in secondary.items()}
    reg = list(dti(d, sh, sorted({a for a in sites if a - 24 not in ws} | via.keys())))
    count = Counter(args[0] for _, nm, args in reg if nm and args[0])
    known = {args[0]: nm for _, nm, args in reg if nm and count[args[0]] == 1}
    pcmap, vtables = compare_names()
    for a, nm, args in reg:
        yield (
            ts(nm),
            hx(a),
            hx(via.get(a)),
            hx(args[1]),
            hx(args[0]),
            ts(known.get(args[2])),
            hx(args[2]),
            args[3] if args[3] is not None else "",
            pcmap.get(nm, ""),
            hxs(vtables.get(nm, [])),
        )


def import_rows(d, db, im, ct):
    for m, v, n, sl, st in im:
        check(len({x for x, y in db[m, n]}) == 1, f"{m} {n:x} missing or ambiguous")
        check(
            (be(d, st - 65536 + 4) & 65535) * 65536
            + ((be(d, st - 65536 + 8) & 65535) ^ 32768)
            - 32768
            == sl,
            "stub slot",
        )
        name, archive = min(db[m, n])
        yield m, v, hx(n), name, hx(sl), hx(st), len(ct[st]), hxs(ct[st]), archive


def spu_rows(d):
    for o, dd, hh, pp, sss in spus(d):
        p = pp[-1]
        note = dd[p[1] : p[1] + p[4]]
        check(p[0] == 4 and note[12:19] == b"SPUNAME", "unexpected SPU note")
        yield (
            ts(note[20:].split(b"\0")[0]),
            hx(o),
            hx(o + 65536),
            hx(hh[4]),
            len(dd),
            len(sss),
            sha(dd),
        )


STARTUP = re.compile(
    rb"(?i)npdrm\.self|/startup|^https?://.*dd-on|^.*?PS3 Jul |publishDDO_PS3|versionlist|exe_version|^(?:addr|port|token|DL|LVer|RVer)=|^start_ur|^next_url|^check_url|^is_kaigai|^is_sorry|^onetime_token|^retry_|^DDON-Viewer|^x-np-ticket|^%s\?version|^Capcom Web|^/dev_hdd|^/USRDIR|^NPJB00627"
)


def extract(folder, image, db, tools):
    d = source(image)
    name = IMAGES[image][0]
    h, sh, ph = hdr(d)
    check(
        all(s[3] - s[4] == 65536 for s in sh if s[1] not in (0, 8) and s[2] & 2),
        "address bias",
    )
    folder = folder / image
    folder.mkdir(exist_ok=True)
    raw = sony.output(tools["ppu-lv2-readelf"], sony.HEADERS, SOURCE / name)
    llvm = sony.output(READELF, sony.HEADERS, SOURCE / name)
    for listing in (raw, llvm):
        sony.validate_headers(listing, h[4], sh, ph)
    (folder / "headers.txt").write_bytes(raw)
    table(
        folder,
        "sections",
        "index type flags va offset size alignment sha256",
        (
            (
                i,
                hx(s[1]),
                hx(s[2]),
                hx(s[3]),
                hx(s[4]),
                s[5],
                s[8],
                sha(at(d, s)) if at(d, s) else "",
            )
            for i, s in enumerate(sh)
        ),
    )
    im = list(imports(d, sh))
    addr = {"game": 0xE8A708, "launcher": 0x85654, "boot": None}[image]
    ct = calls(d, sh, {st for m, v, n, sl, st in im} | {addr})
    table(
        folder,
        "imports",
        "module version nid sdk_name slot_va stub_va direct_bl_count direct_bl_sites sdk_archive",
        import_rows(d, db, im, ct),
    )
    strings_by_va = {a: k for k, ad in stringmap(d, sh).items() for a in ad}
    uses = refs(d, sh, strings_by_va)
    table(
        folder,
        "string-refs",
        "string_va lis_va text",
        (
            (hx(a), hx(site), ts(strings_by_va[a]))
            for a in sorted(uses)
            for site in uses[a]
        ),
    )
    table(
        folder,
        "startup",
        "va file_offset text",
        (
            (hx(a), hx(a - 65536), ts(k))
            for a, k in sorted(strings_by_va.items())
            if STARTUP.search(k)
        ),
    )
    guids = sp.check_output([str(GUID), name], cwd=SOURCE).splitlines()
    if addr:
        table(
            folder,
            "types",
            "name call_va wrapper_va name_va r3_object parent r5_parent r6_value pc_02030004_extension ps4_02020005_vtable",
            registration_rows(d, sh, ct[addr]),
        )
        table(
            folder,
            "spu",
            "note_name file_offset ppu_va local_entry extent sections sha256",
            spu_rows(d),
        )
        check(
            all(
                re.fullmatch(
                    rb"(?:[a-fA-F0-9]{2} ){7}[a-fA-F0-9]{2}",
                    line.split(b": ")[-1].strip(),
                )
                for line in guids
            ),
            "GUID format",
        )
        table(
            folder,
            "spu-guids",
            "ordinal guid",
            (
                (i, line.split(b": ")[-1].decode().replace(" ", ""))
                for i, line in enumerate(guids)
            ),
        )
    else:
        check(not guids and not list(spus(d)), "boot SPU")
    return sha(llvm)


def raw_bytes(path):
    if path.suffix == ".zst":
        return sp.check_output(["zstd", "-qdc", str(path)])
    return path.read_bytes()


def measure(path):
    raw = raw_bytes(path)
    row = {
        "bytes": path.stat().st_size,
        "sha256": sha(path.read_bytes()),
        "raw_bytes": len(raw),
        "raw_sha256": sha(raw),
    }
    if ".tsv" in path.suffixes:
        lines = raw.split(b"\n")
        check(lines.pop() == b"" and len(lines) > 1, path)
        width = lines[0].count(b"\t")
        check(all(line.count(b"\t") == width for line in lines), path)
        row["rows"] = len(lines) - 1
    return row


def read_table(path):
    if not path.exists():
        path = path.with_suffix(".tsv.zst")
    return csv.DictReader(raw_bytes(path).decode("utf8").splitlines(), delimiter="\t")


def verify_ppu(folder, scores):
    raw = raw_bytes(folder / "ppu.txt.zst")
    lines = sony.SDK_LINE.finditer(raw)
    words = unknown = 0
    for row in read_table(folder / "sections.tsv"):
        if int(row["flags"], 16) & 4:
            size = int(row["size"])
            unknown += sony.verify_listing(
                lines, int(row["va"], 16), size, row["sha256"]
            )
            words += size // 4
    check(next(lines, None) is None and words == scores["words"], "PPU coverage")
    check(unknown == scores["sdk_undecoded"], "PPU undecoded count")
    review = sony.review_counts(
        (row["sdk"], row["sn"], row["llvm"])
        for row in read_table(folder / "decode-review.tsv")
    )
    check(all(scores[k] == v for k, v in review.items()), "review totals")
    missed = {
        r["va"]
        for r in read_table(folder / "decode-review.tsv")
        if r["sdk"].startswith(".")
        and r["sn"] == "illegal"
        and r["llvm"] == "<unknown>"
    }
    evidence = list(read_table(folder / "ppu-data.tsv"))
    totals = Counter(r["kind"] for r in evidence if r["va"] in missed)
    flow = scores["flow"]
    check(
        totals == flow["unresolved"]
        and sum(totals.values()) + flow["reached_unresolved"] == len(missed),
        "PPU evidence totals",
    )
    # Rendering checks the address and original four bytes for every annotation.
    for _ in ppu.annotated(raw, evidence):
        pass
    return words


def verify_spus(folder):
    dest = folder / "spu"
    programs = defaultdict(list)
    for row in read_table(dest / "index.tsv"):
        programs[row["elf_sha256"]].append(row)
    for parent in ("launcher", "game"):
        hashes = [r["sha256"] for r in read_table(folder / parent / "spu.tsv")]
        check(
            len(programs) == 34 and hashes == list(programs), "SPU inventory mismatch"
        )
    words = unknown = 0
    files = {"index.tsv"}
    for digest, spans in programs.items():
        name = digest[:16] + ".txt.zst"
        files.add(name)
        lines = sony.SDK_LINE.finditer(raw_bytes(dest / name))
        for span in spans:
            size = int(span["size"])
            count = sony.verify_listing(
                lines, int(span["local_va"], 16), size, span["sha256"]
            )
            check(span["file"] == name and count == int(span["undecoded"]), name)
            words += size // 4
            unknown += count
        check(next(lines, None) is None, "extra SPU listing rows")
    check(files == {p.name for p in dest.iterdir()}, "SPU files")
    print(
        len(programs),
        "SPU programs,",
        words,
        "words checked,",
        unknown,
        "data directives",
    )


def producers():
    return {
        p.name: sha(p.read_bytes().replace(b"\r\n", b"\n"))
        for p in (Path(__file__), Path(sony.__file__), Path(ppu.__file__))
    }


def display_versions():
    """Read the fixed arguments to the two version formatting calls on these builds."""
    launcher, game = source("launcher"), source("game")

    def immediate(d, va, opcode):
        word = be(d, va - 0x10000)
        check(word >> 16 == opcode, f"version argument mismatch at {va:#x}")
        return word & 65535

    def display(d, sites):
        return tuple(
            immediate(d, va, opcode)
            for va, opcode in zip(sites, (0x38C0, 0x38E0, 0x3900), strict=True)
        )

    fmt = cstr(launcher, 0xB3EE68 - 0x10000)
    check(fmt == "%02X.%02X.%03X.%08X.%01X", "launcher version format")
    date = (immediate(launcher, 0x10E74, 0x3D20) << 16) | immediate(
        launcher, 0x10E94, 0x6129
    )
    args = display(launcher, (0x10E88, 0x10E8C, 0x10E90))
    game_fmt = cstr(game, 0x1D1D134 - 0x10000)
    check(game_fmt == "%s%02x.%02x.%03x : %s", "game version format")
    return {
        "launcher": fmt % (*args, date, immediate(launcher, 0x10E7C, 0x3940)),
        "game_display": game_fmt.removeprefix("%s").removesuffix(" : %s")
        % display(game, (0xD6BC88, 0xD6BC8C, 0xD6BC94)),
        "resource": None,
    }


def metadata(sdk_tools, scores):
    tools = {}
    for path in [
        *sdk_tools.values(),
        OBJDUMP,
        READELF,
        GUID,
        Path(shutil.which("zstd")),
    ]:
        tools[path.name] = {"sha256": sha(path.read_bytes())}
        if path == GUID:
            continue
        info = sp.check_output([path, "--version"]).decode().splitlines()
        if path.stem == "ps3bin":
            version = re.search(r"ps3bin\.exe ([0-9.]+)", info[0])[1]
        elif path in (OBJDUMP, READELF):
            version = next(l.strip() for l in info if "version" in l)
        else:
            version = info[0]
        tools[path.name]["version"] = version
    archives = {a.name: sha(a.read_bytes()) for a in sorted(lib.glob("*stub*.a"))}
    images = {}
    for image, (name, digest) in IMAGES.items():
        d = source(image)
        h, _, _ = hdr(d)
        offset = h[4] - 65536
        images[image] = {
            "file": name,
            "bytes": len(d),
            "sha256": digest,
            "descriptor": hx(h[4]),
            "entry": hx(be(d, offset)),
            "toc": hx(be(d, offset + 4)),
            "cross_validation": scores[image],
        }
    return {
        "schema": 3,
        "title": "NPJB00627",
        "versions": display_versions(),
        "kind": "meta",
        "producer_sha256": producers(),
        "python": sys.version.split()[0],
        "tools": tools,
        "compression": ZSTD,
        "tool_archives": {k: v[0] for k, v in sony.ARCHIVES.items()},
        "primary": {
            "ppu-lv2-objdump": sony.PPU,
            "ppu-lv2-readelf": sony.HEADERS,
            "spu-lv2-objdump": [*sony.SPU, "--adjust-vma=<local_va>"],
            "spu-lv2-readelf": sony.SPU_HEADERS,
        },
        "validation": {
            "llvm-objdump": sony.LLVM,
            "llvm-readelf": sony.HEADERS,
            "ps3bin": sony.SNC,
        },
        "sdk": (SDK / "version-SDK").read_text("ascii").strip(),
        "stub_archives": len(archives),
        "stub_set_sha256": sha(json.dumps(archives, sort_keys=True).encode()),
        "comparisons": {p.name: sha(p.read_bytes()) for p in (PC, PS4)},
        "images": images,
    }


def manifest(folder, tools, scores):
    rows = [metadata(tools, scores)]
    for path in sorted(folder.glob("*/*")):
        row = measure(path)
        row.update(kind="dump", path=path.relative_to(folder).as_posix())
        rows.append(row)
    (folder / "manifest.jsonl").write_text(
        "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows),
        encoding="utf8",
        newline="\n",
    )


def verify(folder):
    meta, *rows = map(
        json.loads, (folder / "manifest.jsonl").read_text("utf8").splitlines()
    )
    check(meta["schema"] == 3 and meta["title"] == "NPJB00627", "wrong manifest")
    check(meta["producer_sha256"] == producers(), "producer changed")
    expected = {row["path"] for row in rows}
    actual = {
        p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()
    }
    check(
        len(expected) == len(rows) and actual == expected | {"manifest.jsonl"},
        "inventory mismatch",
    )
    core = {
        "headers",
        "sections",
        "branches",
        "decode-review",
        "descriptors",
        "imports",
        "ppu",
        "ppu-data",
        "startup",
        "string-refs",
        "strings",
    }
    for key in IMAGES:
        check(meta["images"][key]["sha256"] == IMAGES[key][1], "wrong image")
        names = {p.name.split(".")[0] for p in (folder / key).iterdir()}
        check(
            names == core | ({"types", "spu", "spu-guids"} if key != "boot" else set()),
            key,
        )
    for row in rows:
        path = folder / row["path"]
        check(dict(kind="dump", path=row["path"], **measure(path)) == row, path)
    for key in IMAGES:
        print(
            key,
            verify_ppu(folder / key, meta["images"][key]["cross_validation"]),
            "words checked",
            flush=True,
        )
    verify_spus(folder)
    print(len(rows), "verified dumps,", sum(r["bytes"] for r in rows), "stored bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument(
        "--verify", type=Path, nargs="?", const=ROOT / "elf-dumps", metavar="DIR"
    )
    action.add_argument("--generate", type=Path, metavar="NEW_DIR")
    action.add_argument(
        "--listing",
        choices=IMAGES,
        help="print the PPU listing with data and switch annotations",
    )
    args = parser.parse_args()
    check(shutil.which("zstd"), "zstd is required")
    if args.listing:
        folder = ROOT / "elf-dumps" / args.listing
        sys.stdout.buffer.writelines(
            ppu.annotated(
                raw_bytes(folder / "ppu.txt.zst"), read_table(folder / "ppu-data.tsv")
            )
        )
        return
    if args.verify:
        verify(args.verify)
        return
    target = args.generate.resolve()
    check(not target.exists(), "choose an unused output path")
    for exe in (OBJDUMP, READELF, GUID):
        check(exe.is_file(), exe)
    check(
        (SDK / "version-SDK").read_text("ascii").strip() == "475.001", "unexpected SDK"
    )
    for image in IMAGES:
        source(image)
    db = sdkmap()
    with (
        tempfile.TemporaryDirectory() as work,
        tempfile.TemporaryDirectory(dir=target.parent, prefix=".ps3-") as tmp,
    ):
        folder = Path(tmp)
        tools = sony.unpack(Path(work))
        headers = {}
        with ThreadPoolExecutor(3) as pool:
            jobs = {i: pool.submit(disassemble, folder, i, tools) for i in IMAGES}
            export_spus(folder, Path(work), tools)
            for i in IMAGES:
                headers[i] = extract(folder, i, db, tools)
                bulk(folder, i)
            scores = {
                i: dict(job.result(), llvm_headers_sha256=headers[i])
                for i, job in jobs.items()
            }
        manifest(folder, tools, scores)
        verify(folder)
        folder.rename(target)


if __name__ == "__main__":
    main()
