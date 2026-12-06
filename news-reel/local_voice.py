#!/usr/bin/env python3
"""Plan B voice: a free local clone of the user's voice with Chatterbox Multilingual (MIT licence), in case
ElevenLabs is not available. Not wired into build.py; it writes the whole reel voice to one wav for listening/tests.

Setup (fresh container, ~11 GB with the model):
  python3 -m venv ~/voice && . ~/voice/bin/activate
  pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cpu
  pip install chatterbox-tts "setuptools<81"
  Allowed hosts needed: huggingface.co, cdn-lfs.huggingface.co, cas-bridge.xethub.hf.co,
  cas-server.xethub.hf.co, us.aws.cdn.hf.co, download.pytorch.org
Reference sample: the user's own reading (≈70″, lively), cleaned and cut to 12″:
  ffmpeg -i rec.m4a -ac 1 -ar 24000 -af "highpass=f=70,silenceremove=start_periods=1:start_threshold=-45dB:stop_periods=-1:stop_duration=0.4:stop_threshold=-45dB,loudnorm=I=-18:TP=-2" clean.wav
  ffmpeg -i clean.wav -t 12 ref.wav
  (The recording is NOT kept in git: it is the user's voice. Ask the user to upload it again.)
Run:  HF_HUB_DISABLE_XET=1 python local_voice.py script.json ref.wav out.wav
Then: ffmpeg -i out.wav -af "atempo=1.12,loudnorm=I=-14:TP=-1.5" voice.m4a   (the clone speaks ≈12% slower)
Test 6/12: exaggeration 0.5 / cfg 0.5 was the cleanest; ~6 min on CPU for a 45″ reel. Check names with Whisper.
"""
import sys, json, re, time, torch, torchaudio as ta
import os
HERE = os.path.dirname(os.path.abspath(__file__))
from chatterbox.mtl_tts import ChatterboxMultilingualTTS
torch.set_num_threads(4)
cfg = json.load(open(sys.argv[1], encoding="utf-8")); ref = sys.argv[2]; out = sys.argv[3]
pron = json.load(open(os.path.join(HERE, "pronunciations.json"), encoding="utf-8"))
fix = {"ΑΠΟΕΛ": "Αποέλ", "ΑΕΚ": "Αέκ", "ΑΕΛ": "Αέλ"}
def spoken(t):
    for k, v in pron.items():
        if not k.startswith("_"): t = t.replace(k, v)
    for k, v in fix.items(): t = re.sub(rf"\b{k}\b", v, t)
    return t
parts = [cfg["hook"]["voice"], cfg["intro"]["voice"]] + [s["voice"] for s in cfg["stories"]] + [cfg["outro"]["voice"]]
m = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
pieces, t0 = [], time.time()
for p in parts:
    for sent in re.findall(r"[^.!;]+[.!;]?", spoken(p)):
        sent = sent.strip()
        if not sent: continue
        torch.manual_seed(7)
        w = m.generate(sent, language_id="el", audio_prompt_path=ref, exaggeration=0.5, cfg_weight=0.5)
        a = w[0].abs(); win = int(m.sr * 0.02)
        env = torch.nn.functional.avg_pool1d(a[None, None], win, win)[0, 0]
        on = (env > env.max() * 0.04).nonzero()
        if len(on): w = w[:, max(0, on[0].item() * win - int(m.sr * 0.03)): min(w.shape[1], (on[-1].item() + 1) * win + int(m.sr * 0.06))]
        pieces += [w, torch.zeros(1, int(m.sr * (0.26 if sent.endswith("!") else 0.3)))]
    pieces.append(torch.zeros(1, int(m.sr * 0.15)))
wav = torch.cat(pieces, dim=1); ta.save(out, wav, m.sr)
print("done", round(time.time() - t0), "s for", round(wav.shape[-1] / m.sr, 1), "s audio")
