"""Linear-sweep disassemble .text and grep instruction text (regex); print with context."""
import sys, re, pefile, capstone
pe = pefile.PE(sys.argv[1]); base = pe.OPTIONAL_HEADER.ImageBase
pat = re.compile(sys.argv[2]); ctx = int(sys.argv[3]) if len(sys.argv) > 3 else 0
text = next(s for s in pe.sections if s.Name.startswith(b".text"))
code = text.get_data(); cva = base + text.VirtualAddress
md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32); md.skipdata = True
ins = [(i.address, f"{i.mnemonic} {i.op_str}") for i in md.disasm(code, cva)]
for k, (a, s) in enumerate(ins):
    if pat.search(s):
        print("----")
        for a2, s2 in ins[max(0, k - ctx): k + ctx + 1]:
            print((">>" if a2 == a else "  "), f"{a2:#x}: {s2}")
