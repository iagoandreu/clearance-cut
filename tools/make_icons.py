"""Draw the two toolbar icons. usage: python3 tools/make_icons.py resources"""
import zlib, struct, sys, os
def png(path, n, px):
    raw = b''.join(b'\x00' + b''.join(bytes(px(x, y, n)) for x in range(n)) for y in range(n))
    def ch(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', n, n, 8, 6, 0, 0, 0)) + ch(b'IDAT', zlib.compress(raw)) + ch(b'IEND', b''))
BLUE=(40,120,220,255); GREY=(120,120,120,255); RED=(220,60,50,255); NONE=(0,0,0,0)
def clr(x, y, n):
    u, v = x / n, y / n
    cx, cy, r = 0.5, 0.42, 0.22
    d = ((u-cx)**2 + (v-cy)**2) ** .5
    if v > 0.55 and not (d < r + 0.12): return GREY          # block
    if d < r: return BLUE                                    # tool
    if abs(d - (r + 0.08)) < max(0.03, 1.0/n): return RED   # clearance ring
    return NONE
def und(x, y, n):
    u, v = x / n, y / n
    # tool blob bottom, block with straight slot above
    if 0.62 < v and abs(u - 0.5) < 0.18 and v < 0.9: return BLUE
    if v > 0.5 and abs(u - 0.5) > 0.2: return GREY
    if v < 0.45 and abs(u - 0.5) < 0.05 and v > 0.08: return RED
    if 0.3 < v < 0.5 and abs(u - 0.5) < (0.5 - v) * 0.9 + 0.0 and abs(u-0.5) < 0.16: return RED
    return NONE
base = sys.argv[1]
for name, f in (('Clearance', clr), ('Undercut', und)):
    for n in (16, 32, 64):
        png(os.path.join(base, name, '%dx%d.png' % (n, n)), n, f)
