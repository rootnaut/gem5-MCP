"""Give a stripped x86-64 or RISC-V vmlinux its function names back.

Linux keeps a compressed copy of its symbol table (kallsyms) for its own crash
messages. This reads it and writes a copy of the kernel with a normal ELF symbol
table, which GDB and gem5 understand. Needs CONFIG_KALLSYMS and Linux 4.6 to 6.3.
"""
import bisect
import struct
import time
from pathlib import Path

SHT_SYMTAB, SHT_STRTAB, SHT_NOBITS = 2, 3, 8
SHN_ABS = 0xFFF1


def up(n, to):
    return -(-n // to) * to


def sections(elf):
    """(type, address, size) of each section, plus the raw header table."""
    if elf[:6] != b"\x7fELF\x02\x01":
        raise ValueError("not an uncompressed 64-bit ELF kernel (vmlinux)")
    off, = struct.unpack_from("<Q", elf, 0x28)
    count, = struct.unpack_from("<H", elf, 0x3C)
    table = elf[off:off + 64 * count]
    return [struct.unpack_from("<II4QIIQQ", table, 64 * i) for i in range(count)], table


def has_symbols(path):
    return any(s[1] == SHT_SYMTAB for s in sections(Path(path).read_bytes())[0])


def token_table(elf):
    """Offset and contents of the 256-string table, recognised by the index that follows it."""
    digits, at = b"".join(b"%d\0" % d for d in range(10)), -1
    while (at := elf.find(digits, at + 1)) >= 0:
        start = at
        for _ in range(ord("0")):  # the token for "0" is entry 48
            start = elf.rfind(b"\0", 0, start - 1) + 1
        # Padding bytes look like empty strings, so entry 0 may start a few bytes later: the start is 8-aligned.
        for begin in range(up(start, 8) - 8, start + 1):
            if begin % 8:
                continue
            tokens, offsets, p = [], [], begin
            for _ in range(256):
                q = elf.index(b"\0", p)
                offsets.append(p - begin)
                tokens.append(elf[p:q])
                p = q + 1
            index = up(p, 8)
            if struct.unpack_from("<256H", elf, index) == tuple(offsets):
                return begin, tokens
    raise ValueError("this kernel holds no symbol names (built without CONFIG_KALLSYMS, or an unsupported version)")


def kallsyms(elf):
    """All (address, type letter, name) entries, in address order."""
    end, tokens = token_table(elf)
    p = end  # walk back over the markers: rising offsets, one for each 256 names, the first of them 0
    p -= 4 if struct.unpack_from("<I", elf, p - 4)[0] == 0 else 0  # alignment padding
    last, = struct.unpack_from("<I", elf, p - 4)
    count, value = 0, last + 1
    while value:
        p -= 4
        previous, value = value, struct.unpack_from("<I", elf, p)[0]
        if value >= previous:
            raise ValueError("unsupported kallsyms layout")
        count += 1
    # The names lie between here and the symbol count before them.
    for start in range(p - last - 8 & ~7, p - last - 256 * 520, -8):
        n, = struct.unpack_from("<I", elf, start)
        if -(-n // 256) != count:
            continue
        q, names = start + 8, []
        for _ in range(n):
            size = elf[q]
            names.append(b"".join(tokens[t] for t in elf[q + 1:q + 1 + size]).decode(errors="replace"))
            q += 1 + size
            if q > p:
                break
        if len(names) == n and up(q, 8) == p:
            break
    else:
        raise ValueError("unsupported kallsyms layout")
    base, = struct.unpack_from("<Q", elf, start - 8)
    offsets = struct.unpack_from(f"<{n}i", elf, start - 8 - up(4 * n, 8))
    if min(offsets) >= 0:  # no absolute per-CPU symbols (all but x86): every offset counts from the base
        return [(base + o, name[0], name[1:]) for o, name in zip(offsets, names) if name]
    # Negative offsets are relative to the base; the others are absolute (per-CPU variables).
    return [(o if o >= 0 else base - 1 - o, name[0], name[1:]) for o, name in zip(offsets, names) if name]


def add_symbols(src, dst):
    """Write a copy of kernel `src` with a symbol table to `dst`. Returns the number of symbols."""
    elf = Path(src).read_bytes()
    heads, table = sections(elf)
    symbols = kallsyms(elf)
    # A kernel packed in a boot loader has no section at its own addresses, and GDB ignores symbols without one.
    low, high = min(s[0] for s in symbols), max(s[0] for s in symbols)
    if not any(s[2] & 2 and s[3] <= high and low < s[3] + s[5] for s in heads):
        extra = struct.pack("<II4QIIQQ", 0, SHT_NOBITS, 6, low, 0, high + 1 - low, 0, 0, 1, 0)
        heads, table = heads + [struct.unpack("<II4QIIQQ", extra)], table + extra
    alloc = sorted((s[3], s[3] + s[5], i) for i, s in enumerate(heads) if s[2] & 2 and s[3])
    starts = [a[0] for a in alloc]
    addresses = sorted({a for a, _, _ in symbols})
    strings, entries = bytearray(b"\0"), []
    for address, letter, name in symbols:
        k = bisect.bisect_right(starts, address) - 1
        section = alloc[k][2] if k >= 0 and address < alloc[k][1] else SHN_ABS
        nxt = bisect.bisect_right(addresses, address)
        size = addresses[nxt] - address if section != SHN_ABS and nxt < len(addresses) else 0
        kind = 2 if letter in "tTwW" else 1  # function or data
        entries.append((letter.isupper(), struct.pack("<IBBHQQ", len(strings), letter.isupper() << 4 | kind, 0, section, address, size)))
        strings += name.encode() + b"\0"
    entries.sort(key=lambda e: e[0])  # ELF wants local symbols first
    symtab = bytes(24) + b"".join(e[1] for e in entries)
    local = 1 + sum(not e[0] for e in entries)
    out = bytearray(elf) + bytes(up(len(elf), 16) - len(elf))
    sym_at = len(out)
    out += symtab
    str_at = len(out)
    out += strings
    out += bytes(up(len(out), 16) - len(out))
    n, heads_at = len(heads), len(out)
    out += table
    out += struct.pack("<II4QIIQQ", 0, SHT_SYMTAB, 0, 0, sym_at, len(symtab), n + 1, local, 8, 24)
    out += struct.pack("<II4QIIQQ", 0, SHT_STRTAB, 0, 0, str_at, len(strings), 0, 0, 1, 0)
    struct.pack_into("<Q", out, 0x28, heads_at)
    struct.pack_into("<H", out, 0x3C, n + 2)
    part = Path(f"{dst}.{time.time_ns()}")  # two callers may build the same copy at once
    part.write_bytes(out)
    part.replace(dst)
    return len(entries)
