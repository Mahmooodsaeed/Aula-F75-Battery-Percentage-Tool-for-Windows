"""Find code referencing a string at a file offset and disassemble around it."""
import sys, struct, pefile, capstone
pe = pefile.PE(sys.argv[1])
base = pe.OPTIONAL_HEADER.ImageBase
targets = [int(x, 16) for x in sys.argv[2].split(",")]
before = int(sys.argv[3]) if len(sys.argv) > 3 else 400
after = int(sys.argv[4]) if len(sys.argv) > 4 else 80
text = next(s for s in pe.sections if s.Name.startswith(b".text"))
code = text.get_data(); code_va = base + text.VirtualAddress
md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
for off in targets:
    va = base + pe.get_rva_from_offset(off)
    needle = struct.pack("<I", va)
    i = code.find(needle)
    while i != -1:
        site = code_va + i
        print(f"==== ref to {va:#x} (file {off:#x}) at {site:#x}")
        start = max(0, i - before)
        for ins in md.disasm(code[start:i + after], code_va + start):
            mark = ">>" if ins.address <= site < ins.address + ins.size else "  "
            print(mark, f"{ins.address:#x}: {ins.mnemonic} {ins.op_str}")
        i = code.find(needle, i + 1)
