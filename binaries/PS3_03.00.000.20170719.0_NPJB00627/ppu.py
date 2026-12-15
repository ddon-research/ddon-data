"""Static evidence for data inside executable sections of the pinned PS3 images."""

import re
import struct
import sys
from array import array
from collections import Counter

from sony import check

# All three images have the same VA bias. Offsets in this module are PPU VAs.
BIAS = 0x10000
DISPATCH = bytes.fromhex("7c09582e 7c0007b4 7c005a14 7c0903a6 4e800420")
LIS = re.compile(rb"(?=[\x3c-\x3f][\x00\x20\x40\x60\x80\xa0\xc0\xe0])")


def signed16(w):
    return ((w & 65535) ^ 32768) - 32768


def trace(words, seen, pending):
    """Follow both conditional edges, call continuations and direct targets."""
    while pending:
        va = pending.pop()
        while 0 <= va < len(seen) and not seen[va]:
            seen[va] = 1
            w = words[va // 4]
            op = w >> 26
            always = w & 0x02800000 == 0x02800000
            if op in (16, 18):
                sign = 1 << (25 if op == 18 else 15)
                offset = ((w & (sign * 2 - 4)) ^ sign) - sign
                pending.append(offset if w & 2 else va + offset)
                if not w & 1 and (op == 18 or always):
                    break
            elif op == 19 and w & 2047 in (32, 1056) and always:
                break  # unconditional bclr/bcctr without link
            va += 4


def switches(data, words, seen, toc, unknown):
    """Check the indexed load, TOC pointer, compare bound and all relative targets."""
    result = {}
    for m in re.finditer(re.escape(DISPATCH), data):
        base = m.end() + BIAS
        if base not in unknown:
            continue
        (slot,) = [
            toc + signed16(words[v // 4])
            for v in (base - 28, base - 24)
            if words[v // 4] >> 16 == 0x8162
        ]
        check(words[slot // 4] == base, "switch TOC mismatch")
        end = base
        while end in unknown:
            end += 4
        # The range check either branches directly to the dispatch or guards its fallthrough.
        guards = []
        for v in range(base - 0x500, base - 28, 4):
            w = words[v // 4]
            if w & 0xFFE00000 != 0x2B800000 or (w & 65535) + 1 != (end - base) // 4:
                continue
            branch = words[v // 4 + 1]
            if (branch >> 16 == 0x409D and v + 4 + signed16(branch) == base - 28) or (
                v >= base - 0x70 and words[(base - 32) // 4] >> 16 == 0x419D
            ):
                guards.append(v)
        (guard,) = guards
        for va in range(base, end, 4):
            target = base + struct.unpack_from(">i", data, va - BIAS)[0]
            check(
                0 <= target < len(seen)
                and target % 4 == 0
                and seen[target] != 2
                and target not in unknown,
                "bad switch target",
            )
            result[va] = (base, guard, target)
    trace(words, seen, [t for _, _, t in result.values()])
    check(
        all(
            seen[base - 4] == seen[guard] == seen[target] == 1
            for base, guard, target in result.values()
        ),
        "unreached switch",
    )
    return result


def loads(words, seen, data):
    """Bounded straight-line constant propagation. Keep a witness for each load."""
    result = {}
    bases = {}
    for m in LIS.finditer(data, 0, len(seen) - BIAS):
        start = m.start() + BIAS
        if start % 4 or seen[start] != 1:
            continue
        w = words[start // 4]
        reg = w >> 21 & 31
        high = (w & 65535) << 16
        if not reg or high > len(seen) + 32768:
            continue
        regs = {reg: high}
        for site in range(start + 4, min(len(seen), start + 260), 4):
            if not regs or seen[site] != 1:
                break
            w = words[site // 4]
            op = w >> 26
            rt, ra, rb = w >> 21 & 31, w >> 16 & 31, w >> 11 & 31
            if op in (16, 18, 19):
                break
            if op in (12, 14, 15):
                if op == 15:
                    regs.pop(rt, None)
                elif not ra and op == 14:
                    regs[rt] = signed16(w)
                elif ra in regs:
                    regs[rt] = regs[ra] + signed16(w)
                    addr = regs[rt]
                    if BIAS <= addr < len(seen) and addr % 4 == 0 and not seen[addr]:
                        bases.setdefault(addr, (start, site))
                else:
                    regs.pop(rt, None)
                continue
            if op in (32, 48, 50, 58) and ra and ra in regs:
                addr = regs[ra] + signed16(w)
                if op != 58 or not w & 3:
                    width = 8 if op in (50, 58) else 4
                    if addr % width == 0 and BIAS <= addr <= len(seen) - width:
                        for v in range(addr, addr + width, 4):
                            if not seen[v]:
                                result.setdefault(v, ("load", start, site))
            if w & 0xFC0007FF == 0x7C0000CE:  # lvx
                if rb in regs and (not ra or ra in regs):
                    addr = ((regs[ra] if ra else 0) + regs[rb]) & ~15
                    if BIAS <= addr <= len(seen) - 16 and all(
                        not seen[v] for v in range(addr, addr + 16, 4)
                    ):
                        for v in range(addr, addr + 16, 4):
                            result.setdefault(v, ("vector", start, site))
                continue
            if op in (4, 10, 11, 36, 38, 44, 48, 50, 52, 54, 59, 63) or (
                op == 62 and not w & 3
            ):
                continue
            if op in (
                20,
                21,
                23,
                24,
                25,
                26,
                27,
                28,
                29,
                30,
                31,
                33,
                35,
                37,
                39,
                41,
                43,
                45,
                49,
                51,
                53,
                55,
                58,
                62,
            ):
                regs.pop(ra, None)
            regs.pop(rt, None)
    return result, bases


def analyze(data, h, sections, review):
    end = sections[4][3] + sections[4][5]
    words = array("I", bytes(BIAS) + data)
    if sys.byteorder == "little":
        words.byteswap()
    # 2 marks addresses outside executable sections, including alignment gaps.
    seen = bytearray(b"\x02") * end
    for s in sections:
        if s[2] & 4:
            seen[s[3] : s[3] + s[5] : 4] = bytes(s[5] // 4)
    opd = next(s for s in sections if s[3] <= h[4] < s[3] + s[5])
    roots = [words[a // 4] for a in range(opd[3], opd[3] + opd[5], 8)]
    trace(words, seen, roots.copy())
    direct = seen.count(1)
    unknown = {
        int(a, 16)
        for a, _, sdk, sn, llvm in review
        if sdk.startswith(".") and sn == "illegal" and llvm == "<unknown>"
    }
    tables = switches(data, words, seen, words[h[4] // 4 + 1], unknown)
    loaded, bases = loads(words, seen, data)
    # A size, ASCII 'dump', 1 and twenty zero bytes enclosed by a stack frame.
    markers = {}
    pattern = bytes.fromhex(
        "f821ff91 00000020 64756d70 00000001" + "00" * 20 + "38210070 4e800020"
    )
    for m in re.finditer(re.escape(pattern), data):
        start = BIAS + m.start() + 4
        for v in range(start, start + 32, 4):
            markers[v] = start
    repeats = {}
    for va in sorted(loaded):
        repeats.setdefault(words[va // 4], va)
    result = []
    totals = Counter()
    for gap in re.finditer(rb"\0+", seen[::4]):
        lo, hi = 4 * gap.start(), 4 * gap.end()
        if seen[lo - 4] != 1:
            continue
        members = range(lo, hi, 4)
        anchor = next((v for v in members if v in bases), None)
        for va in members:
            w = words[va // 4]
            extra = None
            if va in tables:
                kind = "switch"
                witness, site, extra = tables[va]
            elif va in markers:
                kind, witness, site = "dump_record", markers[va], None
            elif va in loaded:
                kind, witness, site = loaded[va]
            elif va in unknown:
                witness = site = None
                vec = va & ~15
                if (
                    lo <= vec
                    and vec + 16 <= hi
                    and max(data[vec - BIAS : vec - BIAS + 16]) < 32
                    and w
                    and len(set(data[vec - BIAS : vec - BIAS + 16])) >= 4
                ):
                    kind = "mask_candidate"
                elif w == 0:
                    kind = "zero"
                elif anchor is not None:
                    kind = "pool_candidate"
                elif w in repeats:
                    kind = "repeat_candidate"
                    extra = repeats[w]
                    _, witness, site = loaded[extra]
                else:
                    kind = "unclassified"
                if anchor is not None:
                    witness, site = bases[anchor]
                    extra = anchor
            else:
                continue
            if va in unknown:
                totals[kind] += 1
            result.append((va, w, kind, lo, hi, witness, site, extra))
    reached = sum(seen[a] == 1 for a in unknown)
    check(
        sum(totals.values()) + reached == len(unknown), "incomplete PPU classification"
    )
    stats = {
        "descriptors": len(roots),
        "direct_words": direct,
        "traced_words": seen.count(1),
        "tables": len({a for a, _, _ in tables.values()}),
        "reached_unresolved": reached,
        "unresolved": dict(totals),
    }
    return stats, result


def annotated(raw, rows):
    """Yield the SDK text with a derived interpretation beside the original mnemonic."""
    cursor = 0
    for row in rows:
        va = int(row["va"], 16)
        word = row["word"]
        match = raw.find(b"\n" + f"{va:8x}:\t".encode(), cursor)
        check(match >= 0, f"missing SDK address {va:#x}")
        end = raw.index(b"\n", match + 1)
        prefix, values, original = raw[match + 1 : end].split(b"\t", 2)
        check(bytes.fromhex(values).hex() == word, f"SDK word mismatch at {va:#x}")
        kind = row["kind"]
        note = kind
        if row["site_va"]:
            note += f" site={row['site_va']}"
        if row["related_va"]:
            note += (" target=" if kind == "switch" else " related=") + row[
                "related_va"
            ]
        yield raw[cursor : match + 1]
        if kind in {"load", "vector", "switch", "dump_record"}:
            yield (
                b"\t".join((prefix, values, b".long 0x" + word.encode()))
                + b"  # "
                + note.encode()
                + b" | SDK "
                + original
            )
        else:
            yield raw[match + 1 : end] + b"  # " + note.encode()
        cursor = end
    yield raw[cursor:]
