import sys, json, subprocess, os
from vosk import Model, KaldiRecognizer
model = Model("/home/hatch/workspace/models/vosk-small-en-us-0.15")
for inp in sys.argv[1:]:
    wav = inp
    if not inp.endswith(".wav"):
        wav = "/tmp/vosk_test.wav"
        subprocess.run(["ffmpeg","-y","-v","error","-i",inp,"-ac","1","-ar","16000",wav], check=True)
    import wave
    wf = wave.open(wav, "rb")
    rec = KaldiRecognizer(model, wf.getframerate())
    rec.SetWords(True)
    text = []
    while True:
        data = wf.readframes(4000)
        if len(data)==0: break
        if rec.AcceptWaveform(data):
            r=json.loads(rec.Result())
            if r.get("text"): text.append(r["text"])
    r=json.loads(rec.FinalResult())
    if r.get("text"): text.append(r["text"])
    print(inp, "=>", " ".join(text))
