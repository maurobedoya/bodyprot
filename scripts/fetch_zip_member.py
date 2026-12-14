"""Read single files out of a large remote zip with HTTP range requests (no full download).

    python scripts/fetch_zip_member.py <url>                 list the entries
    python scripts/fetch_zip_member.py <url> <dir> <name>... extract those entries into <dir>
"""
import io, sys, zipfile, subprocess
URL = sys.argv[1]
def get(a, b):
    return subprocess.run(["curl", "-sL", "-r", f"{a}-{b}", URL], capture_output=True, check=True).stdout
def size():
    out = subprocess.run(["curl", "-sL", "-r", "0-0", "-D", "-", "-o", "NUL", URL], capture_output=True, text=True).stdout
    return int([l for l in out.splitlines() if l.lower().startswith("content-range")][-1].split("/")[1])
class R(io.RawIOBase):
    def __init__(s): s.size = size(); s.pos = 0
    def seekable(s): return True
    def readable(s): return True
    def tell(s): return s.pos
    def seek(s, o, w=0):
        s.pos = o if w == 0 else s.pos + o if w == 1 else s.size + o; return s.pos
    def readinto(s, buf):
        n = min(len(buf), s.size - s.pos)
        if n <= 0: return 0
        d = get(s.pos, s.pos + n - 1); buf[:len(d)] = d; s.pos += len(d); return len(d)
z = zipfile.ZipFile(io.BufferedReader(R(), buffer_size=4 << 20))
if len(sys.argv) == 2:
    for i in z.infolist()[:60]: print(i.filename, round(i.file_size/1e6, 2))
    print(len(z.infolist()), "entries")
else:
    for name in sys.argv[3:]:
        z.extract(name, sys.argv[2]); print("got", name)
