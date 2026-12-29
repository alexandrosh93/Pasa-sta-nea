"""Results panels for the Stadium evening bulletin."""

import math

from PIL import Image, ImageColor, ImageDraw

from stadium import (
    GRAY,
    INK,
    VOLT,
    WHITE,
    H,
    Stadium,
    W,
    athlete,
    backdrop,
    badge,
    base,
    crop,
    ease,
    label,
    lettering,
    motion_lines,
    photo_path,
    place,
    portrait,
    ribbon,
    smooth,
    source,
)

BLUE = (36, 95, 249)
GOLD = (255, 192, 37)
DARK = (16, 25, 39)


class Results(Stadium):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.next = self.style.get("next", [])
        item = cfg["hook"]
        self.hero = (
            portrait(item, item.get("portrait_width", 1800)) if photo_path(item.get("matte")) else None
        )
        colors = [ImageColor.getrgb(c) for c in item.get("colors", [])] or self.colors
        self.night = backdrop(self.back, colors) if self.hero else None
        self.last = (
            backdrop(self.back, [ImageColor.getrgb(team["color"]) for team in self.next])
            if self.next
            else None
        )
        self.ball = None

    def hook(self, item, t, p, punch=0.94):
        if not self.hero:
            return super().hook(item, t, p, punch)
        frame = self.night.copy()
        if item.get("background_text"):
            label(
                frame,
                item["background_text"],
                532,
                566,
                560,
                (255, 255, 255, 144),
                1090,
                1 + 0.08 * p,
                outline=6,
            )
        athlete(frame, self.hero, 532, 502, 1.03)
        frame.alpha_composite(self.fade)
        motion_lines(frame, t, 14, 60)
        place(frame, ribbon(item["tag"]), 540, 905, 1.08)
        a, b = [line.strip("[]") for line in item["headline"]]
        label(frame, a, 540, 1065, 152, WHITE, 927, 1 + 0.07 * (1 - ease(t / 0.28)))
        if t < punch:
            label(frame, b, 540, 1254, 143, (248, 253, 255, 155), 931, outline=4)
        else:
            label(frame, b, 540, 1254, 143, VOLT, 931, 1 + 0.075 * (1 - ease((t - punch) / 0.23)))
        return frame

    def photo(self, frame, shot, t):
        panel = shot.get("panel")
        if panel == "result":
            self.result(frame, shot, t)
        elif panel == "through":
            self.pass_panel(frame, shot, t)
        elif panel == "streak":
            self.streak(frame, shot, t)
        elif panel == "scenario":
            self.scenario(frame, shot, t)
        elif panel == "fixtures":
            self.fixtures(frame, shot, t)
        elif panel == "wide":
            # Keep both shirts visible with their names above the title.
            frame.paste(INK, (0, 0, W, H))
            frame.paste(
                crop(source(shot["image"]), (W, 920), shot.get("focus", [0.5, 0.45]), 1 + 0.02 * t), (0, 195)
            )
            frame.alpha_composite(self.shade)
            ImageDraw.Draw(frame).line((0, 195, W, 195), GOLD, 5)
            super().photo(frame, shot, t)
        else:
            super().photo(frame, shot, t)

    def pass_panel(self, frame, shot, t):
        """Show the assist and the finish as a pass between two nameplates."""
        place(frame, ribbon(shot.get("pass_tag", "Η ΦΑΣΗ ΤΟΥ ΓΚΟΛ")), 540, 777)
        d = ImageDraw.Draw(frame)
        glow = smooth((t - shot.get("_change", 0.97)) / 0.66)
        assist, scorer = shot["players"]
        for i, (x, y, text, role) in enumerate([(330, 954, assist, "ΑΣΙΣΤ"), (751, 1244, scorer, "ΓΚΟΛ")]):
            v = 1 if i == 0 else 0.65 + 0.35 * glow
            d.polygon(
                [(x - 215, y - 83), (x + 245, y - 83), (x + 213, y + 83), (x - 245, y + 83)],
                BLUE if not i else GOLD,
            )
            label(frame, text, x, y, 76, WHITE if not i else INK, 400, scale=v)
            label(frame, role, 775 if not i else 308, y, 53, WHITE, 310, face=base.F_BOLD)

        def path(q):
            return 320 + q * 430, 1088 + 26 * q - 23 * math.sin(math.pi * q)

        for j in range(13):
            d.line([path(j / 13), path((j + 0.57) / 13)], fill=VOLT if j / 13 <= glow else GRAY, width=7)
        if self.ball is None:
            from stadium import football

            self.ball = football(0.48, size=76)
        place(frame, self.ball, *path(glow), 1 + 0.45 * math.sin(math.pi * glow), rot=-460 * glow)

    def result(self, frame, shot, t):
        d = ImageDraw.Draw(frame)
        place(frame, ribbon(shot["tag"]), 540, 852)
        teams = shot["teams"]
        for j, (num, team) in enumerate(zip(shot["score"], teams)):
            y = 1025 + 196 * j
            orig = 997 * (1 - ease((t - 0.045 * j) / 0.28))
            x = round(orig) * (2 * j - 1)
            d.polygon([(87 + x, y - 87), (1016 + x, y - 87), (986 + x, y + 87), (57 + x, y + 87)], DARK)
            d.polygon(
                [(87 + x, y - 87), (115 + x, y - 87), (85 + x, y + 87), (57 + x, y + 87)],
                ImageColor.getrgb(team["color"]),
            )
            has_logo = bool(team.get("badge"))
            if has_logo:
                badge(frame, team, 205 + x, y, 136)
            label(frame, team["name"], (540 if has_logo else 438) + x, y, 87, WHITE, 426 if has_logo else 583)
            d.line([(787 + x, y - 58), (765 + x, y + 58)], fill=(62, 76, 88), width=2)
            label(frame, str(num), 883 + x, y, 119, WHITE, 139, 1 + 0.14 * (1 - ease(t / 0.34)))
        if shot.get("sub"):
            label(frame, shot["sub"], 540, 1370, 43, VOLT, 850, face=base.F_BOLD)

    def streak(self, frame, shot, t):
        place(frame, ribbon(shot["tag"]), 540, 798)
        count = shot["count"]
        label(
            frame,
            shot.get("stat", f"{count} ΣΤΑ {count}"),
            540,
            1012,
            243,
            WHITE,
            872,
            1 + 0.12 * (1 - ease(t / 0.28)),
        )
        d = ImageDraw.Draw(frame)
        # One mark per win for short runs, a continuous bar for long records.
        if count <= 10:
            step = min(124, 886 / count)
            for i in range(count):
                x = 540 + step * (i - (count - 1) / 2)
                h = round(43 * ease((t - i * 0.8 / count) / 0.18))
                w = round(0.38 * step)
                if h:
                    d.polygon(
                        [
                            (x - w + 8, 1230 - h),
                            (x + w + 8, 1230 - h),
                            (x + w - 8, 1230 + h),
                            (x - w - 8, 1230 + h),
                        ],
                        VOLT,
                    )
                    if h > 30:
                        d.line([(x - 22, 1228), (x - 5, 1244), (x + 24, 1213)], INK, width=10, joint="curve")
        else:
            d.line((120, 1230, 120 + 840 * ease(t / 0.8), 1230), VOLT, 18)
        label(frame, shot["detail"], 540, 1358, 57, WHITE, 840, face=base.F_BOLD)

    def scenario(self, frame, shot, t):
        phase = smooth((t - shot["_change"]) / 0.4)
        state = shot["after"] if phase >= 0.5 else shot["before"]
        d = ImageDraw.Draw(frame)
        frame.alpha_composite(Image.new("RGBA", (W, H), (6, 11, 21, 130)))
        motion_lines(frame, t, 92, 32)
        place(frame, ribbon(state["tag"]), 540, 382)
        label(frame, state["title"], 540, 552, 126, WHITE, 907)
        for i, team in enumerate(shot["rows"]):
            x = round((1 - ease((t - 0.085 * i) / 0.34)) * 1110)
            y = 789 + 204 * i
            d.polygon([(97 + x, y - 92), (1014 + x, y - 92), (982 + x, y + 92), (65 + x, y + 92)], DARK)
            color = ImageColor.getrgb(team["color"])
            d.polygon([(97 + x, y - 92), (134 + x, y - 92), (102 + x, y + 92), (65 + x, y + 92)], color)
            badge(frame, team, x + 226, y, 147)
            label(frame, team["name"], x + 504, y, 83, WHITE, 349)
            start, end = team["points"], team.get("if_points", team["points"])
            changed = start != end
            value = start if phase < 0.5 else end
            scale = abs(2 * phase - 1) if changed else 1
            color = VOLT if changed and phase >= 0.5 else WHITE
            label(frame, str(value), x + 846, y, 120, color, 212, scale)
        label(frame, state["sub"], 540, 1370, 51, VOLT, 832, face=base.F_BOLD)

    def fixtures(self, frame, shot, t):
        """Upcoming matches with a date and a note, e.g. bans or a schedule. hot=true highlights a row."""
        rows = shot["rows"]
        frame.alpha_composite(Image.new("RGBA", (W, H), (6, 11, 21, 150)))
        motion_lines(frame, t, 92, 32)
        place(frame, ribbon(shot["tag"]), 540, 312)
        label(frame, shot["title"], 540, 452, 122, WHITE, 907, 1 + 0.1 * (1 - ease(t / 0.25)))
        step = min(196, 830 // len(rows))
        half = step // 2 - 9
        first = 975 - step * (len(rows) - 1) // 2
        d = ImageDraw.Draw(frame)
        for i, row in enumerate(rows):
            x = round((1 - ease((t - 0.1 * i) / 0.34)) * 1110)
            y = first + step * i
            accent = VOLT if row.get("hot") else GRAY
            lean = round(half * 0.36)
            d.polygon(
                [(82 + lean + x, y - half), (1014 + x, y - half), (1014 - lean + x, y + half), (82 + x, y + half)],
                DARK,
            )
            d.polygon(
                [(82 + lean + x, y - half), (108 + lean + x, y - half), (108 + x, y + half), (82 + x, y + half)],
                accent,
            )
            label(frame, row["date"], 233 + x, y, 62, accent if row.get("hot") else WHITE, 175)
            badge(frame, row, 402 + x, y, half * 1.45)
            for text, dy, h, color, face in (
                (row["name"], -23, 58, WHITE, base.F_BLACK_I),
                (row["note"], 38, 31, accent, base.F_BOLD),
            ):
                line = lettering(text, h, color, 480, face)
                place(frame, line, 494 + line.width // 2 + x, y + dy)

    def recap(self, frame, t, follow):
        if not self.next:
            return super().recap(frame, t, follow)
        frame.paste(self.last)
        frame.alpha_composite(self.shade)
        place(frame, ribbon(self.style.get("cta", "ΓΡΑΨΕ ΣΚΟΡ")), 540, 287)
        for i, team in enumerate(self.next):
            badge(frame, team, 540 + (2 * i - 1) * 223, 494, 205)
        label(frame, "VS", 540, 502, 73, VOLT)
        label(frame, " – ".join(team["name"] for team in self.next), 540, 700, 110, WHITE, 918)
        label(frame, self.style["time"], 540, 891, 161, VOLT, 770)
        label(frame, self.style["venue"], 540, 1033, 42, WHITE, 819, face=base.F_BOLD)
        if follow:
            base.draw_follow(frame, t, self.follow, follow, CY=int(self.cfg.get("follow", {}).get("y", 1220)))
