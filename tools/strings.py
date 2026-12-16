import re, sys
data = open(sys.argv[1], "rb").read()
pat = re.compile(sys.argv[2], re.I)
for m in re.finditer(rb"[\x20-\x7e]{4,}", data):
    s = m.group().decode()
    if pat.search(s): print(hex(m.start()), "A", s)
for m in re.finditer(rb"(?:[\x20-\x7e]\x00){4,}", data):
    s = m.group().decode("utf-16le")
    if pat.search(s): print(hex(m.start()), "W", s)
