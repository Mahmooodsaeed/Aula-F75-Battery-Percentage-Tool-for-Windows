"""List call sites of a function VA with preceding instructions (to see pushed args)."""
import sys, struct, pefile, capstone
pe = pefile.PE(sys.argv[1]); base = pe.OPTIONAL_HEADER.ImageBase
target = int(sys.argv[2], 16); back = int(sys.argv[3]) if len(sys.argv) > 3 else 60
text = next(s for s in pe.sections if s.Name.startswith(b".text"))
code = text.get_data(); cva = base + text.VirtualAddress
md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
for i in range(len(code) - 5):
    if code[i] != 0xE8: continue
    rel = struct.unpack_from("<i", code, i + 1)[0]
    if cva + i + 5 + rel != target: continue
    site = cva + i
    print(f"==== call at {site:#x}")
    ins = list(md.disasm(code[i - back:i + 5], site - back))
    for x in ins[-14:]:
        print(f"   {x.address:#x}: {x.mnemonic} {x.op_str}")
