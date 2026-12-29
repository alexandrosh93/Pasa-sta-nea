"""Local preflight and one frame per shot, with no voice service dependency."""

import math
import re
import shutil

from PIL import Image, ImageColor

from stadium import FPS, INK, ROOT, SPF, base


def pair(items, name):
    if not isinstance(items, list) or len(items) != 2:
        raise ValueError(f"{name} requires two entries in display order")


def validate(cfg, parts):
    if not shutil.which("ffmpeg"):
        raise ValueError("Install ffmpeg first")
    if cfg["engine"] not in ("elevenlabs", "edge", "azure"):
        raise ValueError("Select elevenlabs, edge or azure explicitly")
    if cfg.get("elevenlabs_take") and cfg["engine"] != "elevenlabs":
        raise ValueError("--take requires engine=elevenlabs")
    if cfg["engine"] == "elevenlabs" and not cfg.get("elevenlabs_one_take", True):
        raise ValueError("Stadium uses one continuous ElevenLabs take")
    if not cfg.get("hook") or not cfg["stories"]:
        raise ValueError("A hook and at least one story are required")
    pair(cfg["hook"]["headline"], "hook.headline")
    for warning in base.lint_voice(cfg, base.load_pronunciations(cfg)):
        print("⚠️ ", warning)
    style = cfg.get("stadium", {})
    teams = style.get("teams", [])
    if teams:
        pair(teams, "stadium.teams")
    if style.get("next"):
        pair(style["next"], "stadium.next")
    if not isinstance(style.get("music", False), bool):
        raise TypeError("stadium.music must be a JSON boolean")
    if not 0 <= style.get("effects", 0.45) <= 1:
        raise ValueError("stadium.effects must be between 0 and 1")

    images = set()

    def inspect(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in {"logo", "image", "badge", "matte", "backdrop"} and value:
                    images.add(value)
                if key == "focus":
                    pair(value, "focus")
                    if not all(0 <= n <= 1 for n in value):
                        raise ValueError("Use a normalized focus [x, y] between 0 and 1")
                if key == "color":
                    ImageColor.getrgb(value)
                inspect(value)
        elif isinstance(node, list):
            for item in node:
                inspect(item)

    inspect(cfg)
    missing = [path for path in sorted(images) if not (ROOT / path).is_file()]
    if missing:
        raise ValueError(
            "Missing images relative to news-reel/ (replace the sample paths): " + ", ".join(missing)
        )
    for path in images:
        with Image.open(ROOT / path) as im:
            im.verify()
    for kind, item in parts:
        if not re.search(r"\w", item["voice"]):
            raise ValueError(f"Empty voice in {kind}")
        if kind != "story":
            continue
        for spec in item.get("shots") or [{}]:
            shot = {**item, **spec}
            mode = shot.get("type", "photo")
            if mode not in {"fixture", "photo", "form", "table", "poster", "replay"}:
                raise ValueError(f"Unknown Stadium type: {mode}")
            if mode in {"fixture", "table", "poster", "replay"}:
                pair(teams, mode + ": stadium.teams")
            if mode == "poster" and shot["team"] not in (0, 1):
                raise ValueError("poster.team must be 0 or 1")
            if mode == "table":
                pair(shot["points"], "table.points")
            if mode == "replay":
                if sorted(shot.get("order", [0, 1])) != [0, 1]:
                    raise ValueError("Use [0,1] or [1,0] for the replay home/away order")
                if not shot["goals"] or any(g["team"] not in (0, 1) for g in shot["goals"]):
                    raise ValueError("replay needs goals with team 0 or 1")
            if mode == "form" and not shot["stats"]:
                raise ValueError("form needs stats")
            panel = shot.get("panel")
            if panel:
                if mode != "photo" or not style.get("bulletin"):
                    raise ValueError("Panels require type=photo and stadium.bulletin=true")
                if panel not in {"wide", "result", "streak", "through", "scenario", "fixtures"}:
                    raise ValueError(f"Unknown bulletin panel: {panel}")
            if panel == "result":
                pair(shot["teams"], "result.teams")
                pair(shot["score"], "result.score")
                if not all(type(n) is int and n >= 0 for n in shot["score"]):
                    raise ValueError("Scores must be non-negative integers")
            if panel == "through":
                pair(shot["players"], "through.players")
            if panel == "streak" and (type(shot["count"]) is not int or shot["count"] < 1):
                raise ValueError("A streak needs a positive count")
            if panel == "scenario" and (not shot.get("change_at") or len(shot["rows"]) not in (2, 3)):
                raise ValueError("scenario needs change_at and 2 or 3 rows")
            if panel == "fixtures" and not 1 <= len(shot["rows"]) <= 5:
                raise ValueError("fixtures needs 1 to 5 rows")


def storyboard(scene, parts, sound=None, proof=None):
    """Use local audio if supplied. Otherwise space words evenly for layout review only."""
    timeline = []
    for i, (kind, item) in enumerate(parts):
        if sound:
            track, words, follow = sound[i]
            count = len(track) // SPF
        else:
            tokens = re.findall(r"\w+", item["voice"])
            words = [(j * 0.34, j * 0.34 + 0.32, w) for j, w in enumerate(tokens)]
            follow = base.follow_times(words) if kind == "recap" and scene.follow else None
            duration = max(words[-1][1] + 0.28, follow["tOn"] + 1.65 if follow else 0)
            count = math.ceil(duration * FPS)
        timeline.append((kind, item, words, follow, count))
    total = sum(row[-1] for row in timeline)
    offset = 0
    thumbs = []
    for kind, item, words, follow, count in timeline:
        for image in scene.frames(kind, item, words, follow, count, offset, total, [], preview=True):
            if proof:
                thumbs.append(image.resize((270, 480), Image.Resampling.LANCZOS))
        offset += count
    if proof:
        cols = min(len(thumbs), 4)
        sheet = Image.new("RGB", (cols * 276 + 6, math.ceil(len(thumbs) / cols) * 486 + 6), INK)
        for i, im in enumerate(thumbs):
            sheet.paste(im, (6 + (i % cols) * 276, 6 + (i // cols) * 486))
        sheet.save(proof, quality=93)
        print(f"{proof} · {len(thumbs)} frames · " + ("recorded timings" if sound else "estimated timings"))
