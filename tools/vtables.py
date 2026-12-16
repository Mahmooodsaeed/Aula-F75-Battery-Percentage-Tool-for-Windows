"""Resolve MSVC RTTI -> vtables for classes matching a regex; print slot N and optionally disassemble it."""
import sys, re, struct, pefile, capstone
pe = pefile.PE(sys.argv[1]); base = pe.OPTIONAL_HEADER.ImageBase
data = pe.get_memory_mapped_image()
pat = re.compile(sys.argv[2]); slot = int(sys.argv[3], 16) // 4
dis = len(sys.argv) > 4 and int(sys.argv[4])
md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
u32 = lambda rva: struct.unpack_from("<I", data, rva)[0]
for m in re.finditer(rb"\.\?AV[\w@]+@@", data):
    name = m.group().decode()
    if not pat.search(name): continue
    td_va = base + m.start() - 8
    # COL: sig(0) off(4) cdoff(8) pTD(12) pCHD(16)
    for c in re.finditer(re.escape(struct.pack("<I", td_va)), data):
        col_rva = c.start() - 12
        if col_rva < 0 or u32(col_rva) != 0 or u32(col_rva + 4) != 0: continue
        col_va = base + col_rva
        for v in re.finditer(re.escape(struct.pack("<I", col_va)), data):
            vt = v.start() + 4
            fn = u32(vt + slot * 4)
            print(f"{name} vtable={base+vt:#x} slot[{slot*4:#x}]={fn:#x}")
            if dis:
                code = data[fn - base: fn - base + dis]
                for ins in md.disasm(code, fn):
                    print(f"   {ins.address:#x}: {ins.mnemonic} {ins.op_str}")
                    if ins.mnemonic == "ret": break
