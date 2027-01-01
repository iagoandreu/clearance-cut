"""Remove Undercuts icon: vector redraw of the author's logo drawing on the
32 and 16 px grids, in Fusion's own blues and red (same palette as gen.py). The cube's
faces touch, told apart by tone only; just the gap round the red circle is transparent.
Usage: python3 gen_undercut.py OUT_DIR   (writes und.svg, und16.svg and -dark)"""
import sys

TOP, FRONT, SIDE, RED = '#B5DFFF', '#8CCBFA', '#64AEE3', '#D0515A'

# SIDE runs on under TOP so that no background shows through their shared diagonal.
SHAPES = {
    32: [('M3 6 L9 0 L29 0 L29 20 L23 26 L23 6 Z', SIDE),
         ('M3 6 L9 0 L29 0 L23 6 Z', TOP),
         ('M3 6 L23 6 L23 26 L18 26 L18 16 A5 5 0 0 0 8 16 L8 26 L3 26 Z', FRONT),
         ('M8 16 A5 5 0 0 0 13 21 L8 26 Z', SIDE),
         ('M9 16 A4 4 0 0 1 17 16 A4 4 0 0 1 9 16 Z', RED),
         ('M12 23.5 L14 23.5 L14 28 L16.5 28 L13 32 L9.5 28 L12 28 Z', None)],
    16: [('M1 3 L4 0 L15 0 L15 10 L12 13 L12 3 Z', SIDE),
         ('M1 3 L4 0 L15 0 L12 3 Z', TOP),
         ('M1 3 L12 3 L12 13 L10 13 L10 8 A3.5 3.5 0 0 0 3 8 L3 13 L1 13 Z', FRONT),
         ('M4 8 A2.5 2.5 0 0 1 9 8 A2.5 2.5 0 0 1 4 8 Z', RED),
         ('M6 11 L7 11 L7 13 L9 13 L6.5 16 L4 13 L6 13 Z', None)],
}

for size, name in ((32, 'und'), (16, 'und16')):
    for suffix, arrow in (('', '#3C3C3C'), ('-dark', '#E0E0E0')):
        body = '\n'.join('<path d="%s" fill="%s"/>' % (d, c or arrow) for d, c in SHAPES[size])
        with open('%s/%s%s.svg' % (sys.argv[1], name, suffix), 'w') as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
                    'viewBox="0 0 %d %d">\n%s\n</svg>\n' % (size, size, size, size, body))
