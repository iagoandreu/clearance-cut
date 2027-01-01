"""Clearance Cut icon: Fusion's Combine (red tool, blue target with its notch) plus a
grey LINE round the tool's outline - the clearance - set off by white padding from
both the tool and the target. Integer / half-integer coordinates: crisp pixels."""
import math, sys

BLUE = ('#B5DFFF', '#8CCBFA', '#64AEE3')     # top, front, right
RED = ('#D0515A', '#E07873', '#C44450')


def poly(pts, fill):
    return '<path d="M%s Z" fill="%s"/>' % (' L'.join('%g %g' % p for p in pts), fill)


def offset(pts, d):
    """Outward miter offset of a convex polygon listed clockwise on screen."""
    n = len(pts)
    lines = []
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        ex, ey = b[0] - a[0], b[1] - a[1]
        L = math.hypot(ex, ey)
        nx, ny = ey / L, -ex / L                      # outward for clockwise (y down)
        lines.append(((a[0] + nx * d, a[1] + ny * d), (ex, ey)))
    out = []
    for i in range(n):
        (p, u), (q, v) = lines[i - 1], lines[i]
        den = u[0] * v[1] - u[1] * v[0]
        t = ((q[0] - p[0]) * v[1] - (q[1] - p[1]) * v[0]) / den
        out.append((round(p[0] + u[0] * t, 3), round(p[1] + u[1] * t, 3)))
    return out


def ring(pts, colour, width):
    return ('<path d="M%s Z" fill="none" stroke="%s" stroke-width="%g" stroke-linejoin="miter"/>'
            % (' L'.join('%g %g' % p for p in pts), colour, width))


def picture(size, dark):
    line = '#B0B0B0' if dark else '#5C5C5C'
    pad = '#3B3B3B' if dark else '#FFFFFF'   # padding = the toolbar background
    s = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">'
         % (size, size, size, size)]
    if size == 32:
        s.append('<g transform="translate(1 1)">')
        bt = [(12, 6), (15, 3), (29, 3), (26, 6)]
        br = [(26, 6), (29, 3), (29, 17), (26, 20)]
        bf = [(12, 6), (26, 6), (26, 20), (23, 20), (23, 9), (12, 9)]
        rt = [(4, 16), (7, 13), (18, 13), (15, 16)]
        rr = [(15, 16), (18, 13), (18, 24), (15, 27)]
        rf = [(4, 16), (15, 16), (15, 27), (4, 27)]
        sil = [(4, 16), (7, 13), (18, 13), (18, 24), (15, 27), (4, 27)]
        gap, lw = 2.5, 1.0
    else:
        s.append('<g>')
        bt = [(8, 2), (10, 0), (16, 0), (14, 2)]
        br = [(14, 2), (16, 0), (16, 7), (14, 9)]
        bf = [(8, 2), (14, 2), (14, 9), (12, 9), (12, 4), (8, 4)]
        rt = [(2, 9), (4, 7), (9, 7), (7, 9)]
        rr = [(7, 9), (9, 7), (9, 12), (7, 14)]
        rf = [(2, 9), (7, 9), (7, 14), (2, 14)]
        sil = [(2, 9), (4, 7), (9, 7), (9, 12), (7, 14), (2, 14)]
        gap, lw = 1.5, 1.0
    for p, c in zip((bt, br, bf), (BLUE[0], BLUE[2], BLUE[1])):
        s.append(poly(p, c))
    o = offset(sil, gap)
    s.append(ring(o, pad, lw + 2.0))       # the white padding either side of the line
    s.append(ring(o, line, lw))
    s.append(poly(offset(sil, 0.0), pad))  # padding under the tool too
    for p, c in zip((rt, rr, rf), (RED[0], RED[2], RED[1])):
        s.append(poly(p, c))
    s.append('</g></svg>')
    return '\n'.join(s)


out = sys.argv[1]
for size, name in ((32, 'clr'), (16, 'clr16')):
    open('%s/%s.svg' % (out, name), 'w').write(picture(size, False))
    open('%s/%s-dark.svg' % (out, name), 'w').write(picture(size, True))
