# PS3 NPJB00627 · launcher 03.00.000.20170719.0

Use `uv run --offline --script export.py --listing game` for an annotated PPU listing. Substitute `boot` or `launcher` for the other images. [Reading the annotations](../../docs/reference/ps3-elf-dumps.md#code-and-embedded-data) explains the evidence for jump tables and constants.

The original SDK text remains in `ppu.txt.zst` for each image. The [SPU index](elf-dumps/spu/index.tsv) links the shared programs to their listings by hash.

Run `uv run --offline --script export.py --verify` here with Zstandard on PATH. Only [regeneration](../../docs/reference/ps3-elf-dumps.md#regeneration) needs the SDK and decrypted ELFs. See the [dump reference](../../docs/reference/ps3-elf-dumps.md) for examples and the [manifest](elf-dumps/manifest.jsonl) for provenance.
