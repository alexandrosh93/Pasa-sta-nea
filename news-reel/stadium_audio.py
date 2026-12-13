"""Frame-aligned narration and an original instrumental bed for the Stadium cut."""

import asyncio
import json
import math
import re
import subprocess
from pathlib import Path

import numpy as np

import build as base

SR = base.SR
FPS = base.FPS
SPF = SR // FPS


def edge_speech(text, cfg, tmp):
    """Use the actual word marks, cutting padding only outside spoken phrases."""
    mp3 = str(tmp / "phrase.mp3")
    result, samples, offset = [], [], 0
    for sentence in re.findall(r"[^.!?;…]+[.!?;…]*", text):
        sentence = sentence.strip()
        if not sentence:
            continue
        for attempt in range(4):
            try:
                words = asyncio.run(
                    base._edge(
                        sentence, cfg.get("voice", "el-GR-NestorasNeural"), cfg.get("rate", "+11%"), mp3
                    )
                )
                if not words:
                    raise ValueError("Missing word boundaries")
                break
            except Exception:
                if attempt == 3:
                    raise
        pcm = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", mp3, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
        )
        sound = np.frombuffer(pcm, dtype="<f4")
        voiced = np.flatnonzero(abs(sound) > max(0.001, abs(sound).max() * 0.008))
        first = max(0, voiced[0] - int(0.04 * SR))
        last = min(len(sound), voiced[-1] + int(0.07 * SR))
        # Word marks from the service refer to the untrimmed audio.
        for start, end, word in words:
            a = max(first, round(start * SR))
            b = min(last, round(end * SR))
            result.append(((offset + a - first) / SR, (offset + max(a, b) - first) / SR, word))
        gap = int((0.16 if sentence.endswith("!") else 0.21) * SR)
        samples.extend((sound[first:last], np.zeros(gap, dtype=np.float32)))
        offset += last - first + gap
    return np.concatenate(samples[:-1]), result


def aligned_take(parts, cfg, pron, tmp):
    """Reuse a local recording or obtain a single time-aligned take via the shared cache."""
    if cfg.get("elevenlabs_take"):
        take = Path(base.HERE) / cfg["elevenlabs_take"]
        marks = json.loads(take.with_suffix(".json").read_text(encoding="utf-8"))["words"]
        samples = np.frombuffer(
            subprocess.check_output(
                ["ffmpeg", "-v", "error", "-i", str(take), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
            ),
            dtype="<f4",
        )
    else:
        texts = [base.to_spoken(item["voice"], pron) for _, item in parts]
        samples, rate, words = base.elevenlabs_one_take(texts, cfg, str(tmp), continuous=True)
        if rate != SR:
            raise ValueError(f"Expected {SR} Hz from the voice decoder, received {rate}")
        marks = [{"start": a, "end": b, "text": w} for a, b, w in words]
    # Scribe marks describe the spoken form. Keep the written form on screen.
    lead = 2 * SPF
    tokens = []
    for mark in marks:
        if mark.get("type", "word") != "word" or not re.search(r"\w", mark["text"]):
            continue
        start, end = float(mark["start"]), float(mark["end"])
        if not 0 <= start < end <= len(samples) / SR + 0.15 or start >= len(samples) / SR:
            raise ValueError(f"Invalid timing for {mark['text']}")
        if tokens and start + lead / SR < tokens[-1][0]:
            raise ValueError("Word marks are out of sequence")
        tokens.append(
            (start + lead / SR, min(end, len(samples) / SR) + lead / SR, re.sub(r"[^\w]", "", mark["text"]))
        )
    words = base.restore_words(tokens, pron)
    lines = [re.findall(r"\w+", item["voice"]) for _, item in parts]
    expected = [w for line in lines for w in line]
    if [word.casefold() for _, _, word in words] != [w.casefold() for w in expected]:
        raise ValueError("The recorded words do not match this script. Check the take and pronunciations.")

    words = [(a, b, w) for (a, b, _), w in zip(words, expected)]
    last = math.ceil((lead + len(samples) + 0.32 * SR) / SPF)
    sound = np.pad(samples, (lead, last * SPF - lead - len(samples)))
    first = i = 0
    for (kind, _), line in zip(parts, lines):
        j = i + len(line)
        stop = round((words[j - 1][1] + words[j][0]) * FPS / 2) if j < len(words) else last
        local = [(a - first / FPS, b - first / FPS, w) for a, b, w in words[i:j]]
        follow = None
        if kind == "recap" and cfg.get("follow", {}).get("enabled", True):
            follow = base.follow_times(local)
            extra = first + math.ceil((follow["tOn"] + 1.65) * FPS) - stop
            if extra > 0:
                sound = np.pad(sound, (0, extra * SPF))
                stop += extra
        yield sound[first * SPF : stop * SPF], local, follow
        first, i = stop, j


def level_take(src, dst, target=-14):
    """Use a fixed gain and protect peaks without compressing the voice."""

    def measure(path):
        result = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-i",
                str(path),
                "-af",
                "loudnorm=print_format=json",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(result.stderr[result.stderr.rindex("{") : result.stderr.rindex("}") + 1])
        return float(data["input_i"]), float(data["input_tp"])

    gain = target - measure(src)[0]
    ceiling = -1.95
    for _ in range(6):
        # Oversampling catches peaks between samples before encoding to AAC.
        filters = (
            f"aresample={SR * 4},volume={gain:.2f}dB,alimiter=limit={10 ** (ceiling / 20):.4f}:"
            f"attack=1:release=24:level=false:latency=true,aresample={SR}"
        )
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(src),
                "-af",
                filters,
                "-ar",
                str(SR),
                "-ac",
                "1",
                str(dst),
            ],
            check=True,
        )
        level, peak = measure(dst)
        if abs(level - target) < 0.10 and peak <= -1.6:
            break
        gain += target - level
        ceiling -= max(0, peak + 1.7)
    print(f"Master {level:.1f} LUFS, {peak:.1f} dBTP")
    return dst


def narration(parts, cfg, tmp):
    pron = base.load_pronunciations(cfg)
    engine = cfg["engine"]
    if engine == "elevenlabs":
        yield from aligned_take(parts, cfg, pron, tmp)
        return
    for number, (kind, item) in enumerate(parts):
        text = base.to_spoken(item["voice"], pron)
        if engine == "azure":
            wav = str(tmp / "voice.wav")
            words = base.tts_azure(text, cfg, wav, str(tmp))
            sound, _ = base._read_wav(wav)
        else:
            sound, words = edge_speech(text, cfg, tmp)
        lead = 0.04 if kind == "hook" else 0.11
        words = [(a + lead, b + lead, w) for a, b, w in base.restore_words(words, pron)]
        tail = 0.12 if kind != "recap" else 0.52
        duration = len(sound) / SR + lead + tail
        follow = None
        if kind == "recap" and cfg.get("follow", {}).get("enabled", True):
            follow = base.follow_times(words)
            duration = max(duration, follow["tOn"] + 1.65)
        frames = math.ceil(duration * FPS)
        start = round(lead * SR)
        track = np.zeros(frames * SPF, dtype=np.float32)
        track[start : start + len(sound)] = sound
        print(f"{kind} {number}: {frames} frames · {engine}", flush=True)
        yield track, words, follow


def soundtrack(tracks, hits, follow, destination, music=False, effects=0.45):
    """Underscore at 132 BPM with cut accents and the project's follow cues."""
    voice = np.concatenate(tracks)
    bed = np.zeros(len(voice))
    beat = 60 / 132
    tau = 2 * np.pi

    def add(at, sound, gain):
        start = round(at * SR)
        end = min(len(bed), start + len(sound))
        if end > max(start, 0):
            bed[max(start, 0) : end] += gain * sound[max(-start, 0) : end - start]

    t = base._env(0.55)
    kick = np.sin(tau * (50 * t + 2.45 * (1 - np.exp(-43 * t)))) * np.exp(-10 * t)
    clap = (base._band(0.55, 800, 11500, 12) + 0.36 * np.sin(tau * 195 * t)) * np.exp(-25 * t)
    hat = base._band(0.55, 7000, 15600, 18) * np.exp(-56 * t)
    if music:
        # F minor, Db major, Ab major, Eb major. Leave midrange space for speech.
        chords = [(41, 60, 65, 68), (37, 61, 65, 68), (32, 60, 63, 68), (39, 58, 63, 67)]
        for bar in range(math.ceil(len(voice) / SR / (beat * 4))):
            start = bar * beat * 4
            chord = chords[bar % 4]
            for eighth in range(8):
                at = start + eighth * beat / 2
                if eighth in (0, 3, 5):
                    add(at, kick, 0.085)
                if eighth in (2, 6):
                    add(at, clap, 0.065)
                    add(at + 0.017, clap, 0.029)
                add(at, hat, 0.043 if eighth % 2 else 0.022)
                if eighth in (0, 3, 6):
                    f = 440 * 2 ** ((chord[0] - 69) / 12)
                    bass = (
                        (np.sin(tau * f * t) + 0.34 * np.sin(tau * 2 * f * t))
                        * (1 - np.exp(-45 * t))
                        * np.exp(-6 * t)
                    )
                    add(at + 0.018, bass, 0.045)
                if eighth in (0, 1, 4, 6, 7):
                    f = 440 * 2 ** ((chord[(1, 3, 2, 3, 2, 1, 1, 2)[eighth]] - 69) / 12)
                    pluck = np.sin(tau * f * t + 1.4 * np.sin(tau * f * 2 * t) * np.exp(-15 * t))
                    pluck *= np.minimum(1, t * 250) * np.exp(-12 * t)
                    add(at, pluck, 0.020)
                    add(at + beat * 0.75, pluck, 0.006)
    swoop = base.sfx_whoosh(0.36)
    for i, at in enumerate(hits):
        add(at - 0.205, swoop, 0.19 * effects if i else 0)
        add(at, kick, 0.11 * effects)
        add(at, base.sfx_click(), 0.073 * effects)
    if follow:
        for key, sound, volume in [
            ("tF", base.sfx_pop, 0.12),
            ("tP", base.sfx_whoosh, 0.14),
            ("tTap", base.sfx_click, 0.18),
            ("tOn", base.sfx_notify, 0.11),
            ("tOn", base.sfx_confetti, 0.14),
        ]:
            add(follow[key], sound(), volume * effects)
    bed[-SR // 3 :] *= np.linspace(1, 0, SR // 3)
    mix = np.asarray(voice + bed, dtype="<f4")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "f32le",
            "-ar",
            str(SR),
            "-ac",
            "1",
            "-i",
            "-",
            "-c:a",
            "pcm_f32le",
            str(destination),
        ],
        input=mix.tobytes(),
        check=True,
    )
