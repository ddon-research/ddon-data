# PS3 ELF dumps

Use the [NPJB00627 dump set](../../binaries/PS3_03.00.000.20170719.0_NPJB00627/README.md) to look up PPU addresses, SDK imports and candidate type names on PS3. Reading compressed tables requires Zstandard. Only regeneration needs the [original inputs](inputs-and-builds.md#ps3-elfs).

## Identity and addresses

The directory name combines the launcher version with title ID NPJB00627. The exporter reads version arguments from the original decrypted ELFs. The game resource build remains unknown. No URL patches or emulator state enter the dumps.

| Evidence | Interpretation |
|---|---|
| Launcher call at `0x00010e98`, format at `0x00b3ee68` | r6–r10 supply 3, 0, 0, `0x20170719` and 0. The `lis` at `0x00010e74` and `ori` at `0x00010e94` form the date. Hex formatting yields `03.00.000.20170719.0`, also observed at startup. |
| Game call at `0x00d6bca0`, format at `0x01d1d134` | r6–r8 supply 3, 0 and 0 for the numeric portion of `%s%02x.%02x.%03x : %s`. This yields `03.00.000`. |
| Shared text `HDDGame PS3 Jul 25 2017 13:21:11` at game `0x01d5c288` and launcher `0x00b75b80` | A component timestamp. All three images also contain `publishDDO_PS3_03_00_Master` paths. |
| RPCS3 installation `PARAM.SFO` | Package fields `APP_VER=01.05` and `VERSION=01.00` identify separate version fields. Neither supplies the resource version. |

The PPU (Power Processing Unit) executes big-endian PowerPC code. Each ELF64 entry points to an eight-byte descriptor containing two big-endian 32-bit values. The first is a code address. The second initializes the table of contents register, r2. For these three files, subtract `0x10000` from the virtual address (VA) of a file-backed allocated section to obtain its file offset. This conversion does not apply to zero-initialized memory or to an embedded SPU's local addresses.

| Directory in `elf-dumps/` | Original ELF | Entry descriptor | Code VA | r2 |
|---|---|---|---|---|
| `boot/` | `ddo_boot_NPDRM.elf` | `0x000402a0` | `0x000118d4` | `0x00048f90` |
| `launcher/` | `ddo_launcher_NPDRM.elf` | `0x00de4320` | `0x0007c004` | `0x00e0cee0` |
| `game/` | `DDO_NPDRM.elf` | `0x02106600` | `0x00e80f74` | `0x02132bb8` |

## Files and evidence limits

TSV files have a header, literal tabs, UTF-8 text and LF endings. A blank cell means unknown or inapplicable. Zero is a value. Tables larger than 65,536 bytes and all disassemblies have the suffix `.zst` and use compression level 22.

| File before compression | What a row or listing provides |
|---|---|
| `headers.txt` | Sony SDK `ppu-lv2-readelf -W -h -S -l -s -r` file and program headers, sections, symbols and relocation report. These stripped inputs have a zero-filled section name table and no conventional symbol, relocation or DWARF data. Use numeric section indices. |
| `sections.tsv` | Section type, flags, VA, file offset, size, alignment and SHA-256 of stored bytes. Sections without bytes have no digest. |
| `ppu.txt` | Sony SDK `ppu-lv2-objdump -m Cell:PPU -d -z` over executable sections, including zero words. The byte column preserves words printed as `.long`. |
| `decode-review.tsv` | One row per PPU word that at least one decoder left unresolved. Columns give VA, big-endian word and the three mnemonic fields in SDK GNU, SN Systems and LLVM order. |
| `ppu-data.tsv` | Addresses, bytes and supporting sites for [embedded data](#code-and-embedded-data). Includes loads of constants that happen to decode successfully. |
| `descriptors.tsv` | Every pair in the entry descriptor section. Each target is aligned, in an executable section and paired with the entry TOC. Functions without descriptors can exist. |
| `branches.tsv` | Direct PowerPC branch candidates from opcodes 16 and 18. The absolute and link bits are separate. Indirect jumps and calls through registers are outside this scan. |
| `imports.tsv` | Module, version, numeric function identifier (NID), matching SDK name, slot, stub, relative `bl` count and sites. The exporter reads 44-byte import records from section 10, verifies the stub's slot and matches module plus NID to a unique SDK function name. It reads the NID at offset 8 of `.psp_libgen_markfunc` and the global function in `.sceStub.text`. The archive column gives one matching source. |
| `strings.tsv` | Printable ASCII runs of at least four bytes and candidate NUL-terminated UTF-8 strings containing Japanese characters. The passes can overlap. Code and embedded SPU images are excluded. Other encodings and shorter strings can be missed. |
| `string-refs.tsv` | Candidate references in sections 1–3 from adjacent `lis` and `addi` or `addic` instructions targeting the start of an ASCII run in section 12. This narrower scan includes runs of three bytes. |
| `startup.tsv` | Selected literals concerning startup, versions, browser and paths. Presence alone does not establish a network request. |
| `types.tsv` | Inferred registration sites for game and launcher. Unresolved names retain their call sites. Details below. |
| `spu.tsv` | Game and launcher only. Each embedded Synergistic Processing Unit (SPU) ELF32 has a note name, PPU location, local entry, extent derived from the headers and SHA-256. Note names can be truncated. |
| `spu-guids.tsv` | Separate SDK `scan-spu_guid` results in scan order for game and launcher. Do not join the ordinals to SPU images. The scanner can report more GUIDs than complete ELFs. |

## PPU cross-validation

The [toolchain module](../../binaries/PS3_03.00.000.20170719.0_NPJB00627/sony.py) compares SDK and LLVM readelf output against the ELF entry descriptor, section addresses, offsets and sizes, and segment address ranges. It ignores presentation differences such as the spelling of OS-specific program types. The exporter still reads the ELF directly for the structural tables.

For every four-byte word in every executable section, SDK GNU, SN Systems `ps3bin -de` and `llvm-objdump -d -z` must emit the same address and bytes as the input in the same order. A gap, extra row or byte mismatch stops generation. Only the SDK GNU listing is stored in full. The manifest records hashes of the other listings and the LLVM headers after CRLF normalization.

In the review table, a GNU directive, SN `illegal` or LLVM `<unknown>` marks an unresolved word. For example, at boot VA `0x000239c8` both Sony tools decode `7c674c0e` as `lvlx` while LLVM reports `<unknown>`. The manifest's `sdk_consensus_over_llvm` counts exactly this pattern of matching SDK mnemonics on LLVM misses. `identical_mnemonics` counts exact spelling across all three. Aliases can differ. The comparison does not test operand semantics or establish reachability. Executable sections can include inline data.

## Code and embedded data

The [PPU analysis](../../binaries/PS3_03.00.000.20170719.0_NPJB00627/ppu.py) starts at each descriptor's code pointer. It follows direct branches, conditional fallthrough and return sites of calls, and stops at unconditional returns and indirect jumps. For one compiler switch pattern, it checks the r2-relative pointer, a compare bound, indexed load, sign extension, addition, `mtctr` and `bctr`. Each signed offset is relative to the table base. Targets must be aligned inside executable sections. A second traversal follows those targets. Indirect targets outside this pattern can still be missed. Static reachability cannot establish which paths ran.

Join the two tables by VA within one image. `gap_start` and exclusive `gap_end` bound a region outside the traversal. A region can contain several kinds of data and untraced instructions. The exporter classifies individual words. The [coverage table](status.md#ps3-npjb00627-static-exports) counts only words missed by all three decoders.

| Kind | How to read the evidence columns |
|---|---|
| `switch` | `witness_va` is the table base, `site_va` the range comparison and `related_va` the target. For example, game `0x01923d1c` holds `0x210`, targeting `0x01923f2c`. |
| `load`, `vector` | `witness_va` starts a constant calculation with `lis`. `site_va` reads the word via a scalar load or a 16-byte `lvx`. The scan follows up to 64 straight-line instructions and stops at branches. For example, `lfs` at game `0x000107f0` reads the zero at `0x00010764`. |
| `dump_record` | A matching 32-byte block in both launcher and game contains size 32, ASCII `dump`, 1 and five zero words. The witness is its start. The purpose of the enclosing stub is unknown. |
| `mask_candidate` | A nonzero word belongs to a 16-byte aligned block with at least four distinct byte values, all below 32. This is consistent with a vector permutation mask. |
| `zero` | Zero without a stronger classification. It can represent a constant or padding. |
| `pool_candidate` | Code forms an address in the same gap. The witness and site identify that calculation and the related VA gives the address. It need not reference this exact word. The same optional context is recorded for masks and zeros. |
| `repeat_candidate` | An identical word elsewhere in this image has a load witness. The related VA identifies that copy. |
| `unclassified` | No rule above matched. |

`--listing` streams a derived view. For switches, loads and records it prints `.long`, the evidence and the original SDK interpretation in a comment. Weaker candidates retain their original rendering with a note. `ppu.txt.zst` and `branches.tsv.zst` remain unfiltered. For example, using a branch-looking constant as a direct edge can create a false target.

## Shared SPU listings

The game and launcher embed byte-identical SPU programs. Join either parent's `spu.tsv` column `sha256` to `elf_sha256` in the [shared index](../../binaries/PS3_03.00.000.20170719.0_NPJB00627/elf-dumps/spu/index.tsv). Each row identifies an executable load segment, its offset inside the embedded ELF, local VA, file size in bytes, unresolved word count and segment SHA-256. Open the `file` column under `elf-dumps/spu/`. The filename uses the first 16 hex digits of the ELF hash. Use the full hash for joins.

Each listing starts with `spu-lv2-readelf -W -h -l`. Many embedded images lack section tables. The exporter selects file-backed bytes of executable `PT_LOAD` segments and runs `spu-lv2-objdump -D -z -b binary -m spu:256K -EB --adjust-vma=<local_va>` on each span. The synthetic `.data` label comes from binary input mode. Read addresses in that program's local store. To locate a word in the parent ELF, add the parent's `file_offset`, the index's `elf_offset` and the word's displacement from `local_va`. Zero-fill and non-executable segments are excluded. SPU validation reconstructs the bytes directly against the segment digest. LLVM cross-validation covers the PPU.

## Candidate registrations

The exporter follows direct calls to `0x00e8a708` in the game and `0x00085654` in the launcher. It also recognizes a fixed wrapper prologue with one caller. It tracks constant register values over at most 48 preceding words and clears its state on unrecognized operations. This is a local approximation without a control-flow proof.

The name comes from r4. The proposed object address comes from r3 and the proposed parent from r5. Parent names require a unique named object at that address. The numeric value in r6 has no verified field meaning. The final columns compare names with the PC 02030004 class table and simple named vtables from PS4 02020005. PC hyphens become `::` for the comparison. A shared spelling cannot establish a PS3 extension, class layout or serializer.

For example, the 2026-12-15 game export places a candidate `rItemList` registration at `0x0071e6d8`. The `ipa` extension belongs to the PC reference and `0x023d7530` belongs to the PS4 reference. For a PS3-only example, the launcher import `sceNpManagerRequestTicket2` has NID `0x8297f1ec` and a direct call at `0x000a3804`.

## Search and verification

From `binaries/PS3_03.00.000.20170719.0_NPJB00627` in Git Bash, these commands find a registration, an import, a PPU decode and the local entry of the SPU data transfer program.

```bash
zstd -dcqq elf-dumps/game/types.tsv.zst | rg '^rItemList\t'
zstd -dcqq elf-dumps/launcher/imports.tsv.zst | rg 'sceNpManagerRequestTicket2'
rg '^0x000239c8' elf-dumps/boot/decode-review.tsv
uv run --offline --script export.py --listing game | rg '^ +(10764|1923d1c):'
zstd -dcqq elf-dumps/game/ppu-data.tsv.zst | rg '^0x01923d1c'
zstd -dcqq elf-dumps/spu/cb8956f187d9da85.txt.zst | rg '^ +3050:'
uv run --offline --script export.py --verify
```

The [manifest](../../binaries/PS3_03.00.000.20170719.0_NPJB00627/elf-dumps/manifest.jsonl) starts with schema 3 metadata, display versions, input and tool hashes, all three Python source hashes, command options, comparison counts and compression settings. Each remaining line records one file with stored and uncompressed lengths and SHA-256 values. Verification checks inventory, hashes, table widths, row counts, review totals and both parents' SPU links. It reconstructs every PPU executable section and SPU executable segment from listing addresses and bytes and checks the corresponding digest. This offline check requires only the exporter, Python and Zstandard. Regenerate to repeat the independent tool comparisons. See [Status](status.md#ps3-npjb00627-static-exports) for measured coverage.

## Regeneration

The [exporter](../../binaries/PS3_03.00.000.20170719.0_NPJB00627/export.py) runs under uv with CPython 3.14 and the standard library on Windows. Put `zstd` on PATH. The exporter reads `binaries/PS4_02020005/elf-dumps/symbols/rtti-vtables.derived.txt` in this repository and `D:\ddon-data-s2\client\02030004-v2-classes.tsv` in the adjacent checkout.

| Environment override | Default directory | Purpose |
|---|---|---|
| `DDON_PS3_DIR` | `D:/research/DDON-binaries/IDA9.5/PS3_DDON` | Original decrypted ELFs |
| `DDON_PS3_SDK` | `C:/ps3-sdk-475` | SDK 475.001 stub archives and GUID scanner |
| `DDON_PS3_INSTALL_FILES` | `E:/HackingEmulation/PlayStation 3/PS3 4.75 SDK Offline Installer/InstallFiles` | Offline installer packages for GNU and SN tools |
| `LLVM_BIN` | `C:/msys64/ucrt64/bin` | LLVM readelf and objdump for PPU checks |

Keep the installer subpaths `[157]/PS3_Toolchain_411-Win_420_001.zip` and `[156]/SNCPPUToolchainforPlayStation3v470.1.zip` intact. The exporter checks both SHA-256 values and extracts four SDK420 GNU tools and SN Systems `ps3bin` into a temporary directory. The SN package version is 470.1 and the executable reports 410.0.1226.0. The tools and intermediate SPU images are discarded on exit.

```bash
uv run --offline --script export.py --generate ../NPJB00627-check
uv run --offline --script export.py --verify ../NPJB00627-check
```

Choose an unused output path. Generation checks each source hash, builds in a temporary sibling directory and publishes only after verification. A changed input requires a separate identity and renewed checks of all section, registration and wrapper assumptions.
