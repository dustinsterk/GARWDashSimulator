"""Draws ic7_front.png: the front of the IC7, seen straight on, with the window cut out.
front_outline.json = the outline of its front face, mm: across, down (0, 0 = window centre).
Run again only if the body changes: python3 make_front.py"""
import json, math, os
from PIL import Image, ImageDraw, ImageFilter, ImageChops
HERE = os.path.dirname(os.path.abspath(__file__))
WINDOW_WIDE, WINDOW_HIGH, TOP_RADIUS, BOTTOM_RADIUS = 150.0, 88.8, 10.0, 5.0
WIDE, HIGH, CENTRE_DOWN = 212.0, 130.0, 70.0         # picture, mm; window centre this far down it
SCALE = 10                                           # pixels per mm
DRAWN = SCALE * 2

def place(points):
    return [((x + WIDE / 2) * DRAWN, (y + CENTRE_DOWN) * DRAWN) for x, y in points]

def window(grow):
    half, up, low = WINDOW_WIDE / 2 + grow, -WINDOW_HIGH / 2 - grow, WINDOW_HIGH / 2 + grow
    top, bottom = TOP_RADIUS + grow, BOTTOM_RADIUS + grow
    points = []
    for x, y, radius, start in ((half - top, up + top, top, -90), (half - bottom, low - bottom, bottom, 0),
                                (-half + bottom, low - bottom, bottom, 90), (-half + top, up + top, top, 180)):
        points += [(x + radius * math.cos(math.radians(start + a)), y + radius * math.sin(math.radians(start + a))) for a in range(0, 91, 3)]
    return points

def mask(points):
    picture = Image.new("L", (int(WIDE * DRAWN), int(HIGH * DRAWN)), 0)
    ImageDraw.Draw(picture).polygon(place(points), fill=255)
    return picture

outline = json.load(open(os.path.join(HERE, "front_outline.json")))
body = mask(outline)
edge = body.filter(ImageFilter.MaxFilter(2 * DRAWN // 2 + 1))            # the 1 mm chamfer round the outside
colour = Image.new("RGB", body.size, (14, 15, 16))
shade = Image.new("L", (1, body.size[1])); shade.putdata([int(46 - 16 * row / body.size[1]) for row in range(body.size[1])])
face = shade.resize(body.size)
colour.paste((58, 60, 63), mask=edge)
colour.paste(Image.merge("RGB", (face, face, face.point(lambda v: v + 2))), mask=body)
slope = Image.new("L", (1, body.size[1])); slope.putdata([int(12 + 60 * row / body.size[1]) for row in range(body.size[1])])
slope = slope.resize(body.size)                                          # window chamfer: lit along the bottom, dark at the top
colour.paste(Image.merge("RGB", (slope, slope, slope)), mask=mask(window(1.0)))
picture = colour.convert("RGBA")
picture.putalpha(ImageChops.subtract(edge, mask(window(0.0))))
picture.resize((int(WIDE * SCALE), int(HIGH * SCALE)), Image.LANCZOS).save(os.path.join(HERE, "ic7_front.png"), optimize=True)
