"""Pictures that fill the screen for a moment: a letter, the news on a television, and a card such as "Three years later".

Only the drawing is here. The words are added with the captions (captions.with_words), which can join Bangla, Hindi and Arabic letters.
"""
from PIL import Image, ImageDraw, ImageFilter

from autopilot.sitcom import stage

WORDS = {"letter": 18, "news": 9, "card": 5}  # the most words each can hold; more would stop the story for too long
LETTERS = {"letter": 130, "news": 64, "card": 34}  # and the most letters, so that long words still fit
READER = {"body": "feminine", "hair": "bob", "top": "suit", "top_color": "navy", "accent": "white", "extra": "necklace"}  # who reads the news
INK, WHITE = "&H00402018&", "&H00FFFFFF&"  # as captions write colours: blue, green, red


def seconds(kind: str, text: str) -> float:
    """Long enough to read."""
    return {"letter": 1.6, "news": 1.8, "card": 1.9}[kind] + {"letter": .3, "news": .34, "card": .15}[kind] * len(text.split())


def box(kind: str, size: tuple[int, int]) -> tuple[int, int, int, int]:
    """Where the words go."""
    w, h = size
    if kind == "card":
        return round(w * .08), round(h * .36), round(w * .92), round(h * .62)
    if kind == "letter":
        half = min(round(w * .4), round(h * .5))
        return w // 2 - half + round(half * .2), round(h * .16), w // 2 + half - round(half * .2), round(h * .72)
    x0, y0, x1, y1 = tv(size)
    return x0 + round((x1 - x0) * .05), y1 - round((y1 - y0) * .25), x1 - round((x1 - x0) * .05), y1 - round((y1 - y0) * .07)


def words(kind: str, text: str, sender: str, size: tuple[int, int]) -> list[tuple]:
    """For captions.with_words: (box, words, letter height, colour)."""
    b, small = box(kind, size), min(size)
    if kind == "card":
        return [(b, text, round(small * (.14 if len(text) < 20 else .1)), WHITE)]
    if kind == "news":
        return [(b, text, round(small * (.072 if len(text) <= 40 else .05)), WHITE)]
    out = [(b, text, round(small * (.078 if len(text) < 90 else .06)), INK)]
    if sender:
        short = len(sender) <= 12
        out.append(((b[0] + (b[2] - b[0]) // 2 if short else b[0], b[3], b[2], b[3] + round(size[1] * .09)), sender, round(small * (.066 if short else .044)), INK))
    return out


def letter(room: Image.Image, size: tuple[int, int]) -> Image.Image:
    """A sheet of paper held in front of the room."""
    w, h = size
    im = stage.backdrop(room, size)
    half, top, low = min(round(w * .4), round(h * .5)), round(h * .07), round(h * .86)
    sheet = Image.new("RGBA", (2 * half, low - top), (0, 0, 0, 0))
    d = ImageDraw.Draw(sheet)
    d.rectangle((0, 0, sheet.width - 1, sheet.height - 1), fill=(250, 243, 224), outline=(150, 120, 80), width=4)
    step = round(sheet.height / 13)
    for y in range(step, sheet.height - step // 2, step):
        d.line((round(half * .1), y, sheet.width - round(half * .1), y), fill=(226, 214, 190), width=3)
    for y in (sheet.height // 3, sheet.height * 2 // 3):  # the folds
        d.line((4, y, sheet.width - 5, y), fill=(214, 198, 168), width=6)
        d.line((4, y + 6, sheet.width - 5, y + 6), fill=(255, 252, 240), width=5)
    shade = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(shade).rectangle((w // 2 - half + 16, top + 22, w // 2 + half + 16, low + 22), fill=(0, 0, 0, 130))
    im.alpha_composite(shade.filter(ImageFilter.GaussianBlur(18)))
    im.alpha_composite(sheet, (w // 2 - half, top))
    d, skin, line = ImageDraw.Draw(im), (198, 134, 92), (60, 30, 30)
    for s in (-1, 1):  # a thumb on each lower corner
        x = w // 2 + s * round(half * .82)
        d.rounded_rectangle((x - 90, low - 6, x + 90, h + 80), 70, fill=skin, outline=line, width=6)
        d.rounded_rectangle((x - 34, low - 92, x + 34, low + 90), 34, fill=skin, outline=line, width=6)
        d.rounded_rectangle((x - 19, low - 82, x + 19, low - 42), 17, fill=(240, 200, 175))
    return im


def tv(size: tuple[int, int]) -> tuple[int, int, int, int]:
    """The television's screen in the frame."""
    w, h = size
    wide = min(round(w * .9), round(h * .78 * 16 / 9))
    high = round(wide * 9 / 16) if w >= h else round(wide * 1.05)
    return (w - wide) // 2, round(h * .44) - high // 2, (w + wide) // 2, round(h * .44) + high - high // 2


def news(room: Image.Image, size: tuple[int, int], anchor: Image.Image | None) -> Image.Image:
    """A television in the room with a newsreader at a desk and a red band for the headline. anchor: a standing person; None: only the studio."""
    im = stage.backdrop(room, size)
    x0, y0, x1, y1 = tv(size)
    w, h = x1 - x0, y1 - y0
    scr = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(scr)
    for y in range(h):
        k = y / h
        d.line((0, y, w, y), fill=(round(14 + 20 * k), round(44 + 62 * k), round(96 + 84 * k), 255))
    r, cx, cy = round(h * .36), round(w * .74), round(h * .36)  # a globe behind the reader
    for k in range(5):
        e = round(r * k / 4)
        d.ellipse((cx - e, cy - r, cx + e, cy + r), outline=(70, 140, 205), width=4)
    for k in range(-3, 4):
        y, half = cy + r * k // 4, round(r * (1 - (k / 4) ** 2) ** .5)
        d.line((cx - half, y, cx + half, y), fill=(70, 140, 205), width=4)
    if anchor:
        box_ = anchor.getbbox()
        person = anchor.crop(box_)
        person = person.resize((round(person.width * h * 1.75 / person.height), round(h * 1.75)), Image.LANCZOS)
        person = person.crop((0, 0, person.width, h))
        scr.alpha_composite(person, (max(0, round(w * .36) - person.width // 2), round(h * .07)))
    d = ImageDraw.Draw(scr)
    d.polygon(((round(w * .04), round(h * .68)), (round(w * .96), round(h * .68)), (w, h), (0, h)), fill=(196, 206, 222))
    d.rectangle((round(w * .04), round(h * .665), round(w * .96), round(h * .69)), fill=(240, 244, 250))
    d.rectangle((0, h - round(h * .28), w, h - round(h * .05)), fill=(188, 20, 34))
    d.rectangle((0, h - round(h * .295), w, h - round(h * .28)), fill=(255, 255, 255))
    d.rectangle((0, h - round(h * .05), w, h), fill=(18, 24, 44))
    d.rounded_rectangle((round(w * .04), round(h * .05), round(w * .04) + round(h * .2), round(h * .135)), 10, fill=(206, 24, 38))
    d.ellipse((round(w * .04) + round(h * .018), round(h * .075), round(w * .04) + round(h * .053), round(h * .11)), fill=(255, 255, 255))
    d.text((round(w * .04) + round(h * .125), round(h * .0925)), "LIVE", fill=(255, 255, 255), font=stage.font(round(h * .055)), anchor="mm")
    glass = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(glass).polygon(((round(w * .62), 0), (round(w * .8), 0), (round(w * .5), h), (round(w * .32), h)), fill=(255, 255, 255, 16))
    scr.alpha_composite(glass)
    d, edge = ImageDraw.Draw(im), round(h * .035)
    d.rounded_rectangle((x0 - edge, y0 - edge, x1 + edge, y1 + edge), edge, fill=(22, 22, 28), outline=(70, 70, 82), width=5)
    mid = (x0 + x1) // 2
    d.polygon(((mid - h // 9, y1 + edge), (mid + h // 9, y1 + edge), (mid + h // 6, y1 + edge + h // 12), (mid - h // 6, y1 + edge + h // 12)), fill=(30, 30, 38))
    im.alpha_composite(scr, (x0, y0))
    return im


def card(room: Image.Image, size: tuple[int, int]) -> Image.Image:
    """The next place, dark and out of focus, with a thin line above and below the words."""
    w, h = size
    im = stage.backdrop(room, size)
    im.alpha_composite(Image.new("RGBA", size, (10, 8, 22, 150)))
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = box("card", size)
    for y in (y0, y1):
        d.line((w // 2 - round(w * .16), y, w // 2 + round(w * .16), y), fill=(245, 205, 110), width=max(3, h // 270))
    return im
