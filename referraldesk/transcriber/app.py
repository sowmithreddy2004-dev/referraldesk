"""Voicemail transcription with the open-source Whisper model (faster-whisper, CPU, int8).

Runs as its own small service so the main backend's memory stays predictable.
POST /transcribe with a multipart 'file' (mp3, wav, m4a, ogg, webm, amr) -> {"text", "language", "seconds"}.
The model is built into the image (see Dockerfile), so it needs no internet at run time.
"""
import os
import tempfile
import threading
import time

from fastapi import FastAPI, File, HTTPException, UploadFile

MODEL_NAME = os.getenv("WHISPER_MODEL", "base.en")
MODEL_DIR = os.getenv("WHISPER_DIR", "/models")
MAX_MB = 25

app = FastAPI(title="ReferralDesk transcriber")
_model = None
_lock = threading.Lock()  # one transcription at a time keeps memory flat on a small pod


def model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        _model = WhisperModel(MODEL_NAME, device="cpu", compute_type="int8", download_root=MODEL_DIR)
    return _model


@app.get("/healthz")
def healthz():
    return {"ok": True, "model": MODEL_NAME, "loaded": _model is not None}


@app.post("/transcribe")
def transcribe(file: UploadFile = File(...)):
    data = file.file.read(MAX_MB * 1024 * 1024 + 1)
    if not data or len(data) > MAX_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"Send an audio file up to {MAX_MB} MB")
    suffix = os.path.splitext(file.filename or "audio.mp3")[1][:6] or ".mp3"
    with tempfile.NamedTemporaryFile(suffix=suffix) as f:
        f.write(data)
        f.flush()
        start = time.time()
        with _lock:
            try:
                segments, info = model().transcribe(f.name, beam_size=1, vad_filter=True)
                text = " ".join(s.text.strip() for s in segments)
            except Exception as e:
                raise HTTPException(status_code=422, detail=f"Couldn't read that audio ({type(e).__name__})")
    return {"text": text.strip(), "language": getattr(info, "language", None), "seconds": round(time.time() - start, 1)}
