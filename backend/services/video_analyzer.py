import os
import io
import shutil
import subprocess
import glob
import requests
from config import HF_API_KEY


def _resolve_path_in_base(path_value, base_dir, must_exist=False, must_be_file=False):
    """Resolve and validate a path is contained within base_dir."""
    base_real = os.path.realpath(os.path.abspath(base_dir))
    path_real = os.path.realpath(os.path.abspath(path_value))

    if os.path.commonpath([base_real, path_real]) != base_real:
        raise ValueError("Path is outside the allowed upload directory.")

    if must_exist and not os.path.exists(path_real):
        raise FileNotFoundError(f"Path does not exist: {path_real}")

    if must_be_file and not os.path.isfile(path_real):
        raise ValueError(f"Path is not a file: {path_real}")

    return path_real


def _find_ffmpeg():
    """Locate ffmpeg executable — check PATH first, then common winget install dir."""
    path = shutil.which("ffmpeg")
    if path:
        return path
    # Winget installs ffmpeg here on Windows
    pattern = os.path.expandvars(
        r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\ffmpeg-*\bin\ffmpeg.exe"
    )
    matches = glob.glob(pattern)
    if matches:
        return matches[0]
    raise FileNotFoundError(
        "ffmpeg not found. Install it with: winget install --id Gyan.FFmpeg"
    )


FFMPEG_PATH = _find_ffmpeg()

# ── Whisper transcription via HuggingFace Inference API ──
WHISPER_URL = "https://router.huggingface.co/hf-inference/models/openai/whisper-large-v3-turbo"
WHISPER_HEADERS = {"Authorization": f"Bearer {HF_API_KEY}"}

# ── LLM summarisation via HuggingFace Inference API ──
LLM_URL = "https://router.huggingface.co/v1/chat/completions"
LLM_HEADERS = {
    "Authorization": f"Bearer {HF_API_KEY}",
    "Content-Type": "application/json",
}

SUMMARY_PROMPT = """You are an expert content analyst. Given the transcript of a video,
produce a **clear, well-structured summary** in Markdown that any professional can
understand quickly.

Format your response as:

## Overview
A 2–3 sentence high-level summary of what the video covers.

## Key Points
- Bullet-point the most important facts, decisions, or insights mentioned.
- Keep each bullet concise (1–2 sentences).

## Action Items / Takeaways
- If any next steps, recommendations, or action items are discussed, list them here.
- If none are apparent, state "No explicit action items mentioned."

Guidelines:
- Be faithful to the transcript — do not invent facts.
- Remove filler words and repetition.
- Use professional, clean language.
- Keep the total length to a 2-minute read.
"""


def extract_audio(video_path, audio_path):
    """Extract audio from video using ffmpeg → WAV (16 kHz mono)."""
    cmd = [
        FFMPEG_PATH, "-y", "-i", "--", video_path,
        "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
        "--", audio_path,
    ]
    result = subprocess.run(cmd, capture_output=True, timeout=300)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr.decode(errors='replace')[:500]}")
    return audio_path


def transcribe_audio(audio_path):
    """Send audio to HuggingFace Whisper endpoint and return text."""
    with open(audio_path, "rb") as f:
        audio_bytes = f.read()

    headers = {
        "Authorization": f"Bearer {HF_API_KEY}",
        "Content-Type": "audio/wav",
    }
    resp = requests.post(WHISPER_URL, headers=headers, data=audio_bytes, timeout=120)
    if resp.status_code != 200:
        raise RuntimeError(f"Whisper API error ({resp.status_code}): {resp.text[:500]}")

    data = resp.json()
    # The response is {"text": "..."}
    return data.get("text", "")


def summarize_transcript(transcript):
    """Send transcript to LLM for summarisation."""
    payload = {
        "model": "Qwen/Qwen3-32B",
        "messages": [
            {"role": "system", "content": SUMMARY_PROMPT},
            {"role": "user", "content": f"Here is the video transcript:\n\n{transcript}"},
        ],
        "max_tokens": 1536,
    }

    resp = requests.post(LLM_URL, headers=LLM_HEADERS, json=payload, verify=False, timeout=120)
    if resp.status_code != 200:
        raise RuntimeError(f"LLM API error ({resp.status_code}): {resp.text[:500]}")

    data = resp.json()
    return data["choices"][0]["message"]["content"]


def analyze_video(video_path, upload_folder):
    """Full pipeline: extract audio → transcribe → summarise."""
    safe_video_path = _resolve_path_in_base(video_path, upload_folder, must_exist=True, must_be_file=True)
    audio_path = os.path.join(upload_folder, "temp_audio.wav")
    safe_audio_path = _resolve_path_in_base(audio_path, upload_folder)

    try:
        extract_audio(safe_video_path, safe_audio_path)
        transcript = transcribe_audio(safe_audio_path)
        if not transcript or not transcript.strip():
            return {
                "transcript": "",
                "summary": "No speech detected in the video.",
            }
        summary = summarize_transcript(transcript)
        return {"transcript": transcript, "summary": summary}
    finally:
        # Clean up temp audio
        if os.path.exists(safe_audio_path):
            os.remove(safe_audio_path)
