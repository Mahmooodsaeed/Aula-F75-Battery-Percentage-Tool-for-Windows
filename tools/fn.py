"""Disassemble the whole function containing a VA (start = after int3/padding, end = int3 padding after a ret)."""
import sys, re, pefile, capstone
pe = pefile.PE(sys.argv[1]); base = pe.OPTIONAL_HEADER.ImageBase
data = pe.get_memory_mapped_image()
va = int(sys.argv[2], 16)
r = va - base
s = r
while not (data[s - 1] == 0xCC and data[s - 2] == 0xCC):
    s -= 1
md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
def note(op):
    out = ""
    for h in re.findall(r"0x[0-9a-f]{6,8}", op):
        rr = int(h, 16) - base
        if 0 <= rr < len(data):
            m = re.match(rb"((?:[\x20-\x7e]\x00){4,})", data[rr:rr + 160])
            if m: out += '  ; L"' + m.group(1).decode("utf-16le") + '"'
    return out
last_ret = False
for ins in md.disasm(data[s:s + 6000], base + s):
    if ins.mnemonic == "int3" and last_ret:
        break
    last_ret = ins.mnemonic.startswith("ret") or (last_ret and ins.mnemonic == "int3")
    mark = ">>" if ins.address <= va < ins.address + ins.size else "  "
    print(f"{mark}{ins.address:#x}: {ins.mnemonic} {ins.op_str}{note(ins.op_str)}")
