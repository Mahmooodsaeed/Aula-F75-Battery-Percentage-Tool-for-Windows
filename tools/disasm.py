"""Disassemble N bytes at a VA (stops at the Nth ret if given); annotates string refs."""
import sys, struct, re, pefile, capstone
pe = pefile.PE(sys.argv[1]); base = pe.OPTIONAL_HEADER.ImageBase
data = pe.get_memory_mapped_image()
va = int(sys.argv[2], 16); n = int(sys.argv[3]); rets = int(sys.argv[4]) if len(sys.argv) > 4 else 0
md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
def s_at(v):
    r = v - base
    if not (0 <= r < len(data)): return ""
    b = data[r:r + 120]
    m = re.match(rb"((?:[\x20-\x7e]\x00){4,})", b)
    if m: return "  ; L\"" + m.group(1).decode("utf-16le") + '"'
    m = re.match(rb"([\x20-\x7e]{4,})", b)
    return "  ; \"" + m.group(1).decode() + '"' if m else ""
seen = 0
for ins in md.disasm(data[va - base: va - base + n], va):
    note = ""
    for h in re.findall(r"0x[0-9a-f]{6,8}", ins.op_str):
        note += s_at(int(h, 16))
    print(f"{ins.address:#x}: {ins.mnemonic} {ins.op_str}{note}")
    if ins.mnemonic.startswith("ret"):
        seen += 1
        if rets and seen >= rets: break
