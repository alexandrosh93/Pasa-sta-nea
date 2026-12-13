"""Stadium: a full-bleed, portrait match preview and evening bulletin for the news-reel builder."""

import itertools
import math
import random
import re
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageOps

import build as base
from stadium_audio import FPS, SPF, level_take, narration, soundtrack

ROOT = Path(base.HERE)
W, H = base.W, base.H
WHITE = (247, 249, 246)
INK = (7, 11, 19)
VOLT = (205, 255, 40)
MINT = (44, 242, 152)
GRAY = (181, 193, 202)
ease = base.ease
place = base.place


def clamp(x):
    return min(1.0, max(0.0, x))


def smooth(x):
    x = clamp(x)
    return x * x * (3 - 2 * x)


@lru_cache(maxsize=180)
def lettering(text, height, color=WHITE, width=950, face=base.F_BLACK_I, outline=0):
    """Fit by ink bounds, including Greek accents and italic overhangs."""
    font = base.font(face, min(850, int(height * 1.65)))
    box = font.getbbox(text, stroke_width=outline)
    image = Image.new("RGBA", (box[2] - box[0] + 12, box[3] - box[1] + 12))
    ImageDraw.Draw(image).text(
        (6 - box[0], 6 - box[1]),
        text,
        font=font,
        fill=(0, 0, 0, 0) if outline else color,
        stroke_width=outline,
        stroke_fill=color,
    )
    image = image.crop(image.getbbox())
    w = min(width, round(image.width * height / image.height))
    return image.resize((w, height), Image.Resampling.LANCZOS)


def label(frame, text, x, y, h, color=WHITE, w=950, scale=1, **kwargs):
    place(frame, lettering(text, h, color, w, **kwargs), x, y, scale)


@lru_cache(maxsize=48)
def ribbon(text, color=VOLT):
    text_layer = lettering(text, 34, INK, 790, base.F_BOLD)
    w = text_layer.width + 90
    plate = Image.new("RGBA", (w, 67))
    d = ImageDraw.Draw(plate)
    d.polygon([(14, 0), (w, 0), (w - 14, 66), (0, 66)], color)
    place(plate, text_layer, w // 2, 33)
    return plate


def photo_path(path):
    if path and (ROOT / path).is_file():
        return ROOT / path
    return None


@lru_cache(maxsize=8)
def source(path):
    with Image.open(ROOT / path) as im:
        return ImageOps.exif_transpose(im).convert("RGB")


def crop(photo, size, focus, zoom=1):
    w, h = size
    scale = max(w / photo.width, h / photo.height) * zoom
    sw, sh = w / scale, h / scale
    x = max(0, min(photo.width - sw, focus[0] * photo.width - sw / 2))
    y = max(0, min(photo.height - sh, focus[1] * photo.height - sh / 2))
    return photo.resize(
        size, Image.Resampling.BILINEAR, box=(x, y, min(photo.width, x + sw), min(photo.height, y + sh))
    )


@lru_cache(maxsize=6)
def crest(path):
    badge = Image.open(ROOT / path).convert("RGBA")
    badge = badge.crop(badge.getbbox())
    badge.thumbnail((300, 300), Image.Resampling.LANCZOS)
    return badge


def badge(frame, team, cx, cy, height):
    if photo_path(team.get("badge")):
        mark = crest(team["badge"])
        place(frame, mark, cx, cy, height / max(mark.size))


def gradient(stops):
    a = np.interp(np.arange(H), *zip(*stops)).astype("uint8")
    cover = Image.new("RGBA", (W, H), INK)
    cover.putalpha(Image.fromarray(a[:, None]).resize((W, H)))
    return cover


def backdrop(path, colors):
    """Floodlit stand, club colours and a print screen fading into black."""
    if photo_path(path):
        image = crop(source(path), (W, H), (0.51, 0.5)).filter(ImageFilter.GaussianBlur(2))
        light = np.asarray(image.convert("L"), np.float32) / 255
    else:
        light = 0.3
    y, x = np.ogrid[0:H, 0:W]
    u, v = x / W, y / H
    side = (u + 0.23 * v > 0.60) if len(colors) == 2 else np.zeros((H, W), bool)
    color = np.array(colors, np.float32)[side.astype(int)]
    beam = np.exp(-(((v - 0.43) / 0.34) ** 2))
    glow = np.exp(-(((v - 0.32) / 0.21) ** 2) - ((u - 0.5) / 0.67) ** 2)
    dots = (((x + 3 * (y // 8)) % 8 - 4) ** 2 + (y % 8 - 4) ** 2 < 5) * np.abs(u - 0.5) ** 2
    strength = (0.24 + light * 0.84) * beam + 0.12 * glow - 0.51 * dots * beam
    grain = np.random.default_rng(16).normal(0, 3.2, (H, W))
    rgb = INK + color * strength[..., None] + (grain + 35 * light * beam)[..., None]
    return Image.fromarray(np.uint8(rgb.clip(0, 255))).convert("RGBA")


def portrait(team, width):
    """Anchor a cutout at a point in the source, keeping only the visible area."""
    image = source(team["image"])
    w, h = width, round(width * image.height / image.width)
    fx, fy = team.get("focus", [0.5, 0.25])
    x, y = round(fx * w), round(fy * h)
    left, right = max(0, x - 1100), min(w, x + 1100)
    top, bottom = max(0, y - 650), min(h, y + 1400)
    size = right - left, bottom - top
    box = (left / w, top / h, right / w, bottom / h)

    def region(im):
        return im.resize(size, Image.Resampling.LANCZOS, tuple(a * b for a, b in zip(box, im.size * 2)))

    face = region(image)
    mask = region(Image.open(ROOT / team["matte"]).convert("L"))
    face.putalpha(mask)
    return face, (x - left, y - top)


def athlete(frame, plate, cx, cy, scale):
    image, (x, y) = plate
    left, top = cx - x * scale, cy - y * scale
    x0, y0 = max(0, round(left)), max(0, round(top))
    x1, y1 = min(W, round(left + image.width * scale)), min(H, round(top + image.height * scale))
    if x0 >= x1 or y0 >= y1:
        return
    bounds = (
        max(0.0, (x0 - left) / scale),
        max(0.0, (y0 - top) / scale),
        min(image.width, (x1 - left) / scale),
        min(image.height, (y1 - top) / scale),
    )
    visible = image.resize((x1 - x0, y1 - y0), Image.Resampling.BILINEAR, box=bounds)
    frame.alpha_composite(visible, (x0, y0))


def cue(words, phrase):
    def norm(w):
        return re.sub(r"[^\w]", "", w.casefold())

    tokens = [norm(w) for _, _, w in words]
    wanted = [norm(w) for w in phrase.split()]
    for idx, (start, _, _) in enumerate(words):
        if tokens[idx : idx + len(wanted)] == wanted:
            return round(start * FPS)
    raise ValueError(f"Shot cue not found in narration: {phrase!r}")


def caption_groups(words, text):
    """Keep short endings with their neighbours, e.g. 'στην έδρα του'."""
    groups = base.chunks(words, text)
    for left, right in itertools.pairwise(groups):
        if re.search(r"[.,!?;…]$", left[-1][2]):
            continue
        if len(right) == 1 and len(left) > 2:
            right.insert(0, left.pop())
        if len(left) > 2 and left[-1][2].lower() in {"το", "την", "τον", "στην", "στους", "για", "να", "και"}:
            right.insert(0, left.pop())
    return groups


def captions(frame, groups, t):
    for group in reversed(groups):
        if group[0][0] - 0.025 <= t <= group[-1][1] + 0.105:
            current = max([i for i, word in enumerate(group) if word[0] <= t + 0.025] or [0])
            # Keep a common baseline, including short words without ascenders.
            font = base.font(base.F_XB_I, 76)
            length = sum(font.getlength(w) for _, _, w in group) + 17 * (len(group) - 1)
            scale = min(1.0, 895 / length)
            x = (W - length * scale) / 2
            d = ImageDraw.Draw(frame)
            f = base.font(base.F_XB_I, round(76 * scale))
            for i, (_, _, word) in enumerate(group):
                d.text(
                    (round(x), 1508),
                    word,
                    font=f,
                    anchor="ls",
                    stroke_width=4,
                    stroke_fill=INK,
                    fill=VOLT if i == current else WHITE,
                )
                x += (font.getlength(word) + 17) * scale
            break


def football(angle, size=530):
    """Light a rotating sphere panelled as a truncated icosahedron."""
    axis = np.linspace(-1, 1, size, dtype=np.float32)
    x, y = np.meshgrid(axis, axis)
    radius = x * x + y * y
    z = np.sqrt(np.maximum(0, 1 - radius))
    co, si = math.cos(angle), math.sin(angle)
    u, v = x * 0.94 + y * 0.341, y * 0.94 - x * 0.341
    a, b, c = np.abs(u * co - z * si), np.abs(v), np.abs(u * si + z * co)
    phi = (1 + math.sqrt(5)) / 2
    # Compare distances to the twelve pentagon and twenty hexagon planes.
    pent = [b + phi * c, a + phi * b, c + phi * a]
    hexes = [a + b + c, b * phi + c / phi, a * phi + b / phi, c * phi + a / phi]
    hexes = [f / (phi + 1) for f in hexes]
    first = np.maximum.reduce(pent) / (phi + 2 - 2 / 3)
    second = np.zeros_like(first)
    for plane in hexes:
        second = np.maximum(second, np.minimum(first, plane))
        first = np.maximum(first, plane)
    dark = first > np.maximum.reduce(hexes)
    # Mirror planes also meet at the symmetry axes.
    gap = np.minimum(first - second, np.minimum.reduce([a, b, c]) * 0.9 + (first - hexes[0]))
    seam = np.clip(gap * 123, 0, 1)
    diffuse = np.maximum(0, -0.38 * x - 0.76 * y + 0.53 * z)
    shine = np.maximum(0, -0.28 * x - 0.49 * y + 0.825 * z) ** 34
    base_color = np.where(dark[..., None], [20, 27, 38], [218, 253, 62])
    rgb = base_color * ((0.30 + 0.77 * diffuse) * (0.15 + 0.85 * seam))[..., None]
    rgb += (shine * 101 + 78 * (1 - z) ** 3 + np.sin(x * 460) * np.cos(y * 480) * 3)[..., None]
    rgba = np.dstack([rgb.clip(0, 255), 255 * np.clip((1 - radius) * size * 0.3, 0, 1)])
    return Image.fromarray(rgba.astype("uint8"))


def motion_lines(frame, t, seed, amount=58):
    d = ImageDraw.Draw(frame)
    rnd = random.Random(seed)
    for i in range(amount):
        speed = rnd.uniform(40, 190)
        y = (rnd.uniform(0, 1450) - speed * t) % 1450
        x = (rnd.uniform(-100, W) + speed * t * 0.33) % W
        length = rnd.uniform(2, 13)
        if x < 145 or x > 935 or (y < 1100 and i % 3 == 0):
            d.line(
                (x, y, x + length * 0.4, y - length), rnd.choice([WHITE, VOLT, MINT]), rnd.choice([1, 2, 3])
            )


def wipe(frame, t):
    """Paired slanted bands at the outgoing and incoming sides of a cut."""
    if abs(t) >= 0.185:
        return
    d = ImageDraw.Draw(frame)
    x = W / 2 + t * 6500
    for offset, width, color in [(-225, 22, VOLT), (-165, 92, INK), (0, 252, VOLT), (200, 36, WHITE)]:
        k = x + offset
        d.polygon([(k + 335 - width, 0), (k + 335, 0), (k - 335, H), (k - 335 - width, H)], color)


class Stadium:
    def __init__(self, cfg):
        self.cfg = cfg
        self.style = cfg.get("stadium", {})
        self.teams = self.style.get("teams", [])
        self.pair = len(self.teams) == 2
        self.back = self.style.get("backdrop", cfg.get("hook", {}).get("image"))
        self.colors = [ImageColor.getrgb(c["color"]) for c in self.teams] if self.pair else [(11, 99, 86)]
        self.field = backdrop(self.back, self.colors)
        self.intro_fade = gradient([(0, 0), (1240, 0), (1480, 232), (1640, 255)])
        self.fade = gradient([(0, 180), (320, 0), (800, 0), (1020, 102), (1280, 233), (1520, 254), (H, 250)])
        self.shade = gradient([(0, 225), (265, 43), (660, 0), (890, 55), (1150, 210), (1415, 253), (H, 255)])
        self.brand = base.title_layer(random.Random(7))
        self.brand = self.brand.crop(self.brand.getbbox())
        self.logo = Image.open(ROOT / cfg.get("logo", "assets/logo.png")).convert("RGBA")
        self.follow = base.follow_card(cfg) if cfg.get("follow", {}).get("enabled", True) else None
        self.date = base.reel_date(cfg)
        self.portraits = []
        if self.pair and all(
            photo_path(team.get("matte")) and photo_path(team.get("image")) for team in self.teams
        ):
            self.portraits = [
                portrait(team, team.get("portrait_width", width))
                for team, width in zip(self.teams, (3320, 3140))
            ]

    def header(self, frame, progress, tag=None):
        place(frame, self.brand, 227, 132, 326 / self.brand.width)
        d = ImageDraw.Draw(frame)
        date = self.date
        if self.cfg.get("show_date", True):
            stamp = (
                tag
                or self.style.get("header_tag")
                or f"{base.GR_DAYS[date.weekday()]}   {date.day:02}   {base.GR_MONTHS[date.month - 1]}"
            )
            label(frame, stamp, 881, 132, 33, WHITE, 247, face=base.F_BOLD)
            d.polygon([(732, 109), (742, 109), (730, 154), (720, 154)], VOLT)
        d.rectangle((95, 1599, W - 95, 1602), (54, 62, 70))
        d.rectangle((95, 1599, 95 + int((W - 190) * progress), 1602), VOLT)
        place(frame, self.logo, W // 2, 1713, min(498 / self.logo.width, 115 / self.logo.height))

    def hook(self, item, t, p, punch=0.94):
        frame = self.field.copy()
        if self.portraits:
            label(frame, "VS", 540, 594, 708, (255, 255, 255, 125), 1040, 1 + p * 0.06, outline=6)
            for i, plate in enumerate(self.portraits):
                sign = 2 * i - 1
                x = 533 + sign * (260 + 58 * (1 - ease(t / 0.34)) - 14 * p)
                athlete(frame, plate, x, 549 - 18 * p + 24 * i, 1 + 0.067 * p)
            frame.alpha_composite(self.fade)
        elif photo_path(item.get("image")):
            frame = crop(source(item["image"]), (W, H), item.get("focus", [0.50, 0.43]), 1 + p * 0.1).convert(
                "RGBA"
            )
            frame.alpha_composite(self.shade)
        motion_lines(frame, t, 80)
        place(frame, ribbon(item.get("tag", "ΚΥΠΡΙΑΚΟ ΠΟΔΟΣΦΑΙΡΟ")), 540, 911)
        lines = item["headline"]
        for i, line in enumerate(lines[:2]):
            kick = 1 - ease((t - i * punch) / 0.25)
            if i and t < punch:
                label(frame, line.strip("[]"), 540, 1253, 162, (255, 255, 255, 126), 934, outline=3)
                continue
            label(
                frame,
                line.replace("[", "").replace("]", ""),
                540,
                1055 + 198 * i,
                181 if not i else 170,
                WHITE if not i else VOLT,
                943,
                1 + kick * 0.08,
            )
        return frame

    def intro(self, t, p):
        frame = Image.new("RGBA", (W, H), VOLT)
        d = ImageDraw.Draw(frame)
        for i in range(-2, 8):
            x = i * 320 + int(p * 320)
            d.polygon([(x, 0), (x + 50, 0), (x - 750, H), (x - 800, H)], (186, 239, 29))
        for i in (-1, 0, 1):
            label(
                frame, "ΠΑΣΑ", 540 + (p - 0.5) * 140 * i, 862 + i * 522, 500, (146, 196, 22), 1330, outline=5
            )
        ball = football(t * 4.85)
        y = 520 + 28 * math.cos(6 * p)
        k = 1 + 0.76 * (1 - ease(t / 0.22)) + 4 * smooth((p - 0.74) / 0.26)
        place(frame, ball, 540, y + (k - 1) * 110, k)
        place(
            frame, self.brand, W // 2, 936, (1 + 0.20 * (1 - ease(t / 0.3))) * 975 / self.brand.width, rot=-3
        )
        label(frame, self.cfg.get("kicker", "ΚΥΠΡΙΑΚΟ ΠΟΔΟΣΦΑΙΡΟ"), 540, 1196, 43, INK, 872, face=base.F_BOLD)
        frame.alpha_composite(self.intro_fade)
        place(frame, self.logo, 540, 1714, 465 / self.logo.width)
        return frame

    def fixture(self, frame, t):
        d = ImageDraw.Draw(frame)
        if self.style.get("match_day"):
            place(frame, ribbon(self.style["match_day"]), 540, 515, 1.24 * ease(t / 0.23))
        for i, team in enumerate(self.teams):
            x = 540 + (2 * i - 1) * (258 + 205 * (1 - ease(t / 0.34)))
            badge(frame, team, x, 810, 245)
            label(frame, team["name"], x, 1002, 81, WHITE, 391)
        place(frame, ribbon("VS"), 540, 844, 1.15)
        d.line((80, 1080, 1000, 1080), fill=(127, 139, 145), width=2)
        label(frame, self.style["time"], 540, 1206, 182, VOLT, 873, 1 + 0.18 * (1 - ease(t / 0.32)))
        label(
            frame, self.style.get("ground", self.style["venue"]), 540, 1361, 45, WHITE, 800, face=base.F_BOLD
        )

    def poster(self, shot, plate, t, p):
        i = shot["team"]
        frame = plate.copy()
        team = self.teams[i]
        n = shot["number"]
        label(frame, n, 516, 568, 585, WHITE, 1000, 1 + 0.30 * (1 - ease(t / 0.29)) + 0.03 * p)
        athlete(frame, self.portraits[i], 533 - 54 * i + 25 * p, 522 - 38 * p, 0.69 + 0.046 * p)
        frame.alpha_composite(self.fade)
        motion_lines(frame, t, 23 + i)
        badge(frame, team, 154, 915, 143 * ease(t / 0.25))
        label(frame, shot["title"], 540, 1150 + 100 * (1 - ease(t / 0.32)), 157, VOLT, 933)
        label(frame, shot["detail"], 540, 1305, 58, WHITE, 930, face=base.F_BOLD)
        return frame

    def photo(self, frame, shot, t):
        place(frame, ribbon(shot["tag"]), 540, 940)
        for i, line in enumerate(shot["headline"][:2]):
            dx = (1 - ease((t - i * 0.045) / 0.32)) * 515
            color = VOLT if "[" in line else WHITE
            title = line.replace("[", "").replace("]", "")
            label(
                frame,
                title,
                540 + dx * (2 * i - 1),
                1095 + i * 157,
                min(153 - i * 13, round(1710 / max(1, len(title)))),
                color,
                930,
            )
        if not photo_path(shot.get("image")) and shot.get("body"):
            lines = base.wrap(shot["body"], base.font(base.F_SEMI, 55), 900)
            for i, line in enumerate(lines[:5]):
                label(frame, line, 540, 370 + i * 93, 49, WHITE, 920, face=base.F_SEMI)

    def form(self, frame, shot, t):
        place(frame, ribbon(shot["tag"]), 540, 935)
        d = ImageDraw.Draw(frame)
        stats = shot["stats"]
        width = 930 / len(stats)
        for i, (number, name) in enumerate(stats):
            x = 75 + (i + 0.5) * width
            k = ease((t - 0.1 * i) / 0.34)
            label(frame, number, x, 1143, 208, VOLT if not i else WHITE, int(width * 0.84), scale=k)
            label(frame, name, x, 1329, 47, WHITE, int(width * 0.82), face=base.F_BOLD)
            if i:
                d.line((x - width / 2, 1040, x - width / 2, 1342), width=2, fill=(132, 151, 154))

    def replay(self, shot, marks, f):
        """Step through a previous fixture in its own home/away order."""
        goals = shot["goals"]
        i = sum(m <= f for m in marks[:-1]) - 1
        goal = goals[i]
        t = (f - marks[i]) / FPS
        p = (f - marks[i]) / (marks[i + 1] - marks[i])
        lens = 1 + 0.064 * p + 0.09 * (1 - ease(t / 0.28))
        frame = Image.new("RGBA", (W, H), INK)
        frame.paste(crop(source(goal["image"]), (W, 990), goal.get("focus", [0.50, 0.45]), lens), (0, 198))
        frame.alpha_composite(self.shade)
        if i and t < 0.12:
            frame.alpha_composite(
                Image.new("RGBA", (W, 990), (255, 255, 255, round(56 * (1 - t / 0.12)))), (0, 198)
            )
        d = ImageDraw.Draw(frame)
        d.line((0, 197, W, 197), self.colors[goal["team"]], 5)
        place(frame, ribbon(shot["tag"] + "   /   " + str(goal["minute"]) + "′"), 540, 832)
        d.polygon([(82, 898), (1032, 898), (988, 1193), (38, 1193)], (16, 25, 38))
        for k, side in enumerate(shot.get("order", [0, 1])):
            team = self.teams[side]
            hot = goal["team"] == side
            x = 213 + k * 654
            xnum = 415 + k * 250
            score = sum(g["team"] == side for g in goals[: i + 1])
            accent = self.colors[side]
            start = 82 + k * 475
            d.polygon([(start, 898), (start + 475, 898), (start + 473, 910), (start - 2, 910)], accent)
            badge(frame, team, x, 1018, 133)
            label(frame, team["name"], x, 1137, 42, WHITE, 222, face=base.F_BOLD)
            pop = 1 + 0.28 * (1 - ease(t / 0.25)) if hot else 1
            label(frame, str(score), xnum, 1040, 179, WHITE, 150, scale=pop)
        d.rectangle((508, 1035, 572, 1048), WHITE)
        label(frame, goal["player"], 540, 1252, 60, WHITE, 850)
        # A rail of goal minutes, with a bright marker on the goal being shown.
        n = len(goals)
        xs = [round(540 + (k - (n - 1) / 2) * 724 / max(1, n - 1)) for k in range(n)]
        y = 1334
        d.line((xs[0], y, xs[-1], y), fill=(71, 84, 101), width=5)
        if i:
            cursor = xs[i - 1] + round((xs[i] - xs[i - 1]) * ease(t / 0.23))
            d.line((xs[0], y, cursor, y), fill=VOLT, width=6)
        for k, x in enumerate(xs):
            radius = 14 if k == i else 9
            d.ellipse((x - radius, y - radius, x + radius, y + radius), fill=VOLT if k <= i else GRAY)
            label(
                frame,
                str(goals[k]["minute"]) + "′",
                x,
                1387,
                37,
                VOLT if k == i else WHITE if k < i else GRAY,
                120,
                face=base.F_BOLD,
            )
        return frame

    def table(self, frame, shot, previous, t):
        d = ImageDraw.Draw(frame)
        place(frame, ribbon("ΒΑΘΜΟΙ  /  ΠΡΩΤΑΘΛΗΜΑ"), 540, 406)
        label(frame, shot["title"], 540, 582, 170, WHITE, 910, scale=1 + 0.1 * (1 - ease(t / 0.23)))
        for i, team in enumerate(self.teams):
            y = 880 + i * 253
            accent = self.colors[i]
            d.polygon([(92, y - 115), (1025, y - 115), (985, y + 115), (52, y + 115)], INK)
            d.polygon([(92, y - 115), (140, y - 115), (100, y + 115), (52, y + 115)], accent)
            badge(frame, team, 236, y, 155)
            name = lettering(team["name"], 89, WHITE, 330)
            place(frame, name, 364 + name.width // 2, y)
            before, after = previous.get("points", shot["points"])[i], shot["points"][i]
            roll = smooth(t / 0.4) if before != after else 1
            color = VOLT if after >= max(shot["points"]) else WHITE
            wheel = Image.new("RGBA", (275, 208))
            if roll < 1:
                label(wheel, str(before), 137, 104 - 210 * roll, 144, WHITE, 252)
            label(wheel, str(after), 137, 104 + 210 * (1 - roll), 144, color, 252)
            place(frame, wheel, 836, y)
        gap = abs(shot["points"][0] - shot["points"][1])
        title = f"ΔΙΑΦΟΡΑ   /   {gap} ΒΑΘΜΟΙ" if gap else "ΙΣΟΒΑΘΜΙΑ"
        if gap == 1:
            title = "ΔΙΑΦΟΡΑ   /   1 ΒΑΘΜΟΣ"
        label(frame, title, 540, 1341, 53, VOLT, 870, face=base.F_BOLD)

    def recap(self, frame, t, follow):
        frame.alpha_composite(self.shade)
        if self.pair and self.style.get("time") and not self.style.get("bulletin"):
            for i, team in enumerate(self.teams):
                badge(frame, team, 540 + (2 * i - 1) * 222, 442, 218)
            label(frame, "VS", 540, 456, 75, VOLT)
            match = "  –  ".join(team["name"] for team in self.teams)
            label(frame, match, 540, 665, 117, WHITE, 940)
            label(frame, self.style["time"], 540, 845, 185, VOLT, 840)
            label(frame, self.style["venue"], 540, 1008, 41, WHITE, 780, face=base.F_BOLD)
        else:
            for i, story in enumerate(self.cfg["stories"][:4]):
                line = " ".join(story["headline"]).replace("[", "").replace("]", "")
                label(frame, line, 540, 406 + i * 161, 85, VOLT if i % 2 else WHITE, 900)
        if follow:
            base.draw_follow(frame, t, self.follow, follow, CY=int(self.cfg.get("follow", {}).get("y", 1220)))

    def frames(self, kind, item, words, follow, count, offset, total, hits, preview=False):
        groups = caption_groups(words, item["voice"])
        shots = item.get("shots") or [{}]
        cuts = [0] + [cue(words, shot["at"]) for shot in shots[1:]] + [count]
        if any(b <= a for a, b in itertools.pairwise(cuts)):
            raise ValueError(f"Shot markers must be in spoken order: {cuts}")
        for idx, spec in enumerate(shots):
            start, end = cuts[idx : idx + 2]
            shot = {**item, **spec}
            mode = shot.get("type", "photo") if kind == "story" else kind
            previous = shots[idx - 1] if idx else {}
            hits.append((offset + start) / FPS)
            if mode == "hook":
                punch = cue(words, shot["punch_at"]) / FPS if shot.get("punch_at") else 0.94
                if punch < count / FPS:
                    hits.append(offset / FPS + punch)
            if shot.get("change_at"):
                change = cue(words, shot["change_at"])
                if not start <= change < end:
                    raise ValueError(f"change_at must be inside its shot: {shot['change_at']}")
                shot["_change"] = (change - start) / FPS
            if mode == "poster" and not self.portraits:
                mode = "photo"
            if mode == "poster":
                plate = backdrop(self.back, [self.colors[shot["team"]]])
            elif mode == "replay":
                marks = [start] + [cue(words, g["at"]) for g in shot["goals"][1:]] + [end]
                if not shot["goals"] or any(a >= b for a, b in itertools.pairwise(marks)):
                    raise ValueError(f"Goal markers must be in spoken order: {marks}")
                hits.extend((offset + m) / FPS for m in marks[1:-1])
            elif mode in ("fixture", "photo", "form"):
                path = shot.get("image")
                plate = source(path) if photo_path(path) else self.field
            elif mode == "table":
                plate = backdrop(shot.get("image"), self.colors)
                plate = Image.blend(plate, Image.new("RGBA", (W, H), INK), 0.37)
            if preview:
                # A contact sheet samples every shot and both sides of a change.
                if mode == "replay":
                    frames = [a + int((b - a) * 0.64) for a, b in itertools.pairwise(marks)]
                elif shot.get("change_at"):
                    frames = [(start + change) // 2, min(end - 1, change + FPS)]
                elif mode == "intro":
                    frames = [start + (end - start) // 2]
                elif mode == "hook":
                    frames = [min(end - 1, start + round((punch + 0.25) * FPS))]
                else:
                    frames = [start + int((end - start) * 0.68)]
            else:
                frames = range(start, end)
            for f in frames:
                t = (f - start) / FPS
                elapsed = f / FPS
                p = (f - start) / (end - start)
                if mode == "hook":
                    frame = self.hook(shot, t, p, punch)
                elif mode == "intro":
                    frame = self.intro(t, p)
                elif mode == "poster":
                    frame = self.poster(shot, plate, t, p)
                elif mode == "replay":
                    frame = self.replay(shot, marks, f)
                elif mode == "table":
                    frame = plate.copy()
                    motion_lines(frame, elapsed, 127, 34)
                    self.table(frame, shot, previous, t)
                elif mode == "recap":
                    frame = self.field.copy()
                    self.recap(frame, t, follow)
                else:
                    zoom = 1 + 0.08 * p + 0.08 * (1 - ease(t / 0.4))
                    frame = crop(plate, (W, H), shot.get("focus", [0.50, 0.45]), zoom).convert("RGBA")
                    frame.alpha_composite(self.shade)
                    if mode == "fixture":
                        self.fixture(frame, t)
                    elif mode == "form":
                        self.form(frame, shot, t)
                    else:
                        self.photo(frame, shot, t)
                if mode != "intro":
                    self.header(frame, (offset + f + 1) / total, shot.get("header_tag"))
                captions(frame, groups, elapsed)
                if not preview and f < 6 and offset:
                    wipe(frame, elapsed)
                if not preview and count - f <= 5 and offset + count < total:
                    wipe(frame, (f - count) / FPS)
                yield frame


def settings(cfg):
    """Stadium-only defaults. Leave previous layouts and episode JSON untouched."""
    cfg = {
        "engine": "elevenlabs",
        "elevenlabs_voice": "ph7fdc8fp13C4spMbl27",
        "elevenlabs_model": "eleven_v4",
        "elevenlabs_format": "mp3_44100_128",
        "elevenlabs_settings": {"stability": 0.53, "similarity_boost": 0.74},
        "elevenlabs_loudness": -14,
        **cfg,
    }
    cfg["pronunciations"] = {"ΑΕΚ": "Άεκ", "ΑΠΟΕΛ": "Αποέλ", **cfg.get("pronunciations", {})}
    return cfg


def segments(cfg):
    outro = dict(cfg["outro"])
    if cfg.get("follow", {}).get("enabled", True) and not re.search(
        "φόλοου|follow", outro["voice"], re.IGNORECASE
    ):
        outro["voice"] += " Κάνε φόλοου για να μη χάνεις τίποτα!"
    parts = [("hook", cfg["hook"])] if cfg.get("hook") else []
    parts.append(("intro", cfg["intro"]))
    parts.extend(("story", s) for s in cfg["stories"])
    parts.append(("recap", outro))
    return parts


def render(cfg, out, *, check=False, proof=None):
    """Check all shots locally before the first paid request."""
    from stadium_check import storyboard, validate

    cfg = settings(cfg)
    parts = segments(cfg)
    validate(cfg, parts)
    if cfg.get("stadium", {}).get("bulletin"):
        from stadium_results import Results

        scene = Results(cfg)
    else:
        scene = Stadium(cfg)
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        # Reused audio is fully checked even in offline mode. Never synthesize in --check/--proof.
        sound = list(narration(parts, cfg, tmp)) if cfg.get("elevenlabs_take") else None
        storyboard(scene, parts, sound, proof)
        if check or proof:
            print("Stadium OK · offline · 0 credits")
            return
        if not sound:
            sound = list(narration(parts, cfg, tmp))
        counts = [len(track) // SPF for track, _, _ in sound]
        total = sum(counts)
        hits, offset, follow = [], 0, None
        command = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "-s",
            f"{W}x{H}",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "17",
            "-pix_fmt",
            "yuv420p",
            tmp / "picture.mp4",
        ]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            for (kind, item), (_, words, marks), count in zip(parts, sound, counts):
                print(f"{kind:6s} {offset / FPS:5.2f}s", flush=True)
                if marks:
                    follow = {key: value + offset / FPS for key, value in marks.items()}
                for image in scene.frames(kind, item, words, marks, count, offset, total, hits):
                    encoder.stdin.write(image.tobytes())
                offset += count
        if encoder.returncode:
            raise subprocess.CalledProcessError(encoder.returncode, command)
        soundtrack(
            [s[0] for s in sound],
            hits,
            follow,
            tmp / "mix.wav",
            scene.style.get("music", False),
            scene.style.get("effects", 0.45),
        )
        if cfg.get("engine") == "elevenlabs":
            audio = level_take(tmp / "mix.wav", tmp / "final.wav", cfg.get("elevenlabs_loudness", -14))
        else:
            audio = base.loudnorm(
                str(tmp / "mix.wav"), str(tmp / "final.wav"), cfg.get("loudness", -13), -1.5
            )
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                tmp / "picture.mp4",
                "-i",
                audio,
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                out,
            ],
            check=True,
        )
        cover = Path(out).with_name(Path(out).stem + "-cover.jpg")
        hero = scene.hook(cfg["hook"], 1.25, 0.65, punch=0)
        scene.header(hero, 0, cfg["hook"].get("header_tag"))
        hero.convert("RGB").save(cover, quality=95)
        print(f"cover: {cover}")
        print(f"done: {out} ({total / FPS:.2f}s)")
