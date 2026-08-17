"""
Podcast Generator — script writing (Gemini) + text-to-speech (Gemini TTS with
gTTS fallback), extracted from main.py's /api/generate/podcast and
/api/generate/audio route handlers so the WhatsApp pipeline can call the same
logic directly, without going through HTTP.

No imports from main.py, routes, or DB helpers — config passed as args.
Callers (main.py routes, whatsapp_workflow_routes.py) own request validation
and any DB persistence; this module only generates content and never raises
FastAPI-specific exceptions.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import re
from typing import List, Optional

logger = logging.getLogger("contentai.podcast_generator")


def _strip_fences(text: str) -> str:
    text = text.strip()
    for fence in ("```json", "```JSON", "```"):
        if text.startswith(fence):
            text = text[len(fence):].strip()
            if text.endswith("```"):
                text = text[:-3].strip()
            break
    return text


# ── Script generation (Gemini) ─────────────────────────────────────────────────

def generate_podcast_script(
    model,
    topic:            str,
    website_name:     str,
    duration_minutes: int = 5,
    blog_content:      str = "",
) -> dict:
    """
    Generate a production-ready podcast script. Returns the parsed episode
    dict (episode_title, episode_description, segments, show_notes,
    social_media, seo_keywords). Falls back to a single FULL SCRIPT segment
    if Gemini doesn't return valid JSON. Never raises.
    """
    blog_ref = (
        f"\n\nSOURCE CONTENT TO ADAPT INTO THIS EPISODE:\n{blog_content[:3000]}"
        if blog_content else ""
    )
    target_words = duration_minutes * 140  # ~140 wpm average speaking pace

    prompt = f"""You are a professional podcast scriptwriter for {website_name}.
Create a production-ready podcast script that sounds completely natural and human when spoken aloud.
{blog_ref}

Requirements:
- Topic: {topic}
- Duration: {duration_minutes} minutes (~{target_words} spoken words)
- Brand: {website_name}

Return ONLY raw JSON (no markdown fences, no extra text):
{{
  "episode_title": "Compelling episode title under 70 chars",
  "episode_description": "2-3 sentence show description for podcast directories",
  "duration_estimate": "{duration_minutes} min",
  "segments": [
    {{"name": "COLD OPEN", "duration": "~30 sec", "tone": "[Intriguing, mid-thought hook]", "script": "A gripping cold open that drops the listener into a compelling moment..."}},
    {{"name": "INTRO & OVERVIEW", "duration": "~1 min", "tone": "[Warm, energetic, welcoming]", "script": "Welcome to [Show by {website_name}]! Today we're talking about {topic}..."}},
    {{"name": "CONTEXT — WHY THIS MATTERS", "duration": "~{max(1, duration_minutes // 6)} min", "tone": "[Conversational, building curiosity]", "script": "Before we jump in, some context on why this topic matters right now..."}},
    {{"name": "DEEP DIVE — PART 1", "duration": "~{duration_minutes // 3} min", "tone": "[Focused, informative but conversational]", "script": "Alright, let's start with the fundamentals here..."}},
    {{"name": "DEEP DIVE — PART 2", "duration": "~{duration_minutes // 3} min", "tone": "[Enthusiastic, story-driven]", "script": "Now here's where it gets really interesting..."}},
    {{"name": "PRACTICAL TAKEAWAYS", "duration": "~2 min", "tone": "[Clear, actionable, energized]", "script": "Alright, let's make this actionable. Here's what I want you to walk away with..."}},
    {{"name": "OUTRO & CALL TO ACTION", "duration": "~1 min", "tone": "[Warm, grateful, inviting]", "script": "That's a wrap on today's episode! If this was valuable, please [subscribe/share]..."}}
  ],
  "show_notes": "## Show Notes\\n\\n**Episode:** [Title]\\n**Duration:** {duration_minutes} min\\n\\n### Key Points\\n- Point 1\\n- Point 2\\n- Point 3\\n\\n### Timestamps\\n[00:00] Cold Open\\n[00:30] Intro\\n[01:30] Context\\n...",
  "social_media": {{
    "twitter": "Punchy tweet under 280 chars with 2-3 hashtags",
    "linkedin": "Professional LinkedIn post — 3 short paragraphs, one strong insight, no hashtag spam",
    "instagram": "Casual instagram caption with line breaks, relatable tone, 5-8 hashtags"
  }},
  "seo_keywords": ["keyword1", "keyword2", "keyword3", "keyword4", "keyword5"]
}}

WRITING RULES:
1. Use contractions everywhere: I'm, you're, we've, it's, don't — never stiff formal constructions
2. Natural speech patterns: "And here's the thing...", "So basically...", "Right?", "You know what I mean?"
3. Delivery cues: [pause], [laugh], [slow down here], [emphasize this]
4. Every segment should sound like a different natural moment in real conversation"""

    # response_mime_type forces constrained JSON decoding at the API level —
    # prevents malformed JSON (unescaped quotes/newlines in script text)
    # rather than just hoping a prompt instruction is enough.
    try:
        raw = model.generate_content(
            prompt, generation_config={"response_mime_type": "application/json"},
        ).text
    except Exception:
        raw = model.generate_content(prompt).text
    stripped = _strip_fences(raw)
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        try:
            from json_repair import repair_json
            repaired = json.loads(repair_json(stripped))
            if repaired:
                return repaired
        except Exception:
            pass
        logger.warning("generate_podcast_script: non-JSON response, falling back to single segment")
        return {
            "episode_title": topic,
            "episode_description": f"Episode about {topic} from {website_name}",
            "duration_estimate": f"{duration_minutes} min",
            "segments": [{"name": "FULL SCRIPT", "duration": f"{duration_minutes} min", "tone": "", "script": raw}],
            "show_notes": "",
            "social_media": {"twitter": "", "linkedin": "", "instagram": ""},
            "seo_keywords": [],
        }


def script_to_speech_text(script: dict) -> str:
    """Flatten a generated script's segments into one plain-text block for TTS."""
    return "\n\n".join(seg.get("script", "") for seg in script.get("segments", []))


# ── Text-to-speech ──────────────────────────────────────────────────────────────

def _clean_for_tts(text: str) -> str:
    text = re.sub(r'\[[^\]]+\]', ', ', text)              # [pause] → natural comma pause
    text = re.sub(r'#{1,6}\s+', '', text)                  # strip markdown headers
    text = re.sub(r'\*{1,2}([^*]+)\*{1,2}', r'\1', text)   # strip bold/italic
    text = re.sub(r'={3,}.*?={3,}', ' ', text, flags=re.DOTALL)
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def _chunk_text(text: str, max_chars: int = 2800) -> List[str]:
    sentences = re.split(r'(?<=[.!?]) +', text)
    chunks, cur = [], ""
    for s in sentences:
        if len(cur) + len(s) + 1 > max_chars and cur:
            chunks.append(cur.strip())
            cur = s
        else:
            cur = (cur + " " + s).strip()
    if cur:
        chunks.append(cur)
    return chunks or [text[:max_chars]]


def _pcm_to_wav(pcm: bytes, sample_rate: int = 24000) -> bytes:
    import wave
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    buf.seek(0)
    return buf.read()


def _pcm_to_mp3(pcm: bytes, sample_rate: int = 24000) -> Optional[bytes]:
    """
    Encode Gemini TTS's raw PCM (24kHz, mono, 16-bit) straight to MP3.

    WhatsApp does not accept WAV — its supported audio types are OGG(opus),
    AMR, 3GP, AAC and MPEG. Sending the WAV this module used to produce made
    Twilio reject every podcast preview with error 63019, silently, for every
    client on every run (confirmed against Twilio's message logs across all
    five live client numbers). MP3 is the safest of the supported types and
    also cuts the file ~5x, well clear of WhatsApp's media size ceiling.

    Returns None if the encoder isn't available, so callers can fall back to
    WAV rather than losing the episode entirely — the audio is still used on
    the client's website, where WAV is perfectly fine.
    """
    try:
        import lameenc
    except ImportError:
        logger.warning("_pcm_to_mp3: lameenc not installed — falling back to WAV")
        return None
    try:
        enc = lameenc.Encoder()
        enc.set_bit_rate(64)              # plenty for single-voice speech
        enc.set_in_sample_rate(sample_rate)
        enc.set_channels(1)
        enc.set_quality(2)                # 2 = high quality, still fast
        return enc.encode(pcm) + enc.flush()
    except Exception as exc:
        logger.warning("_pcm_to_mp3: encoding failed (%s) — falling back to WAV", exc)
        return None


def generate_audio(script_text: str, api_key: str, voice: str = "Kore") -> Optional[dict]:
    """
    Convert script_text to speech. Tries Gemini TTS first, falls back to gTTS.
    Returns {"audio": base64_str, "format": "wav"|"mp3", "size_kb": int,
    "engine": str, "voice": str}, or None if both engines fail.
    """
    text = _clean_for_tts(script_text)
    if not text:
        return None

    if api_key:
        try:
            from google import genai as ng
            from google.genai import types as gt

            client = ng.Client(api_key=api_key)
            chunks = _chunk_text(text)
            all_pcm = b""

            for chunk in chunks[:4]:   # max 4 chunks ≈ ~10 min podcast
                # Gemini TTS occasionally 500s transiently — one retry here
                # is cheap and avoids dropping the whole episode to gTTS's
                # noticeably lower-quality voice over a one-off API hiccup.
                last_exc = None
                for attempt in range(2):
                    try:
                        resp = client.models.generate_content(
                            model="gemini-2.5-flash-preview-tts",
                            contents=chunk,
                            config=gt.GenerateContentConfig(
                                response_modalities=["AUDIO"],
                                speech_config=gt.SpeechConfig(
                                    voice_config=gt.VoiceConfig(
                                        prebuilt_voice_config=gt.PrebuiltVoiceConfig(voice_name=voice)
                                    )
                                ),
                            ),
                        )
                        pcm = resp.candidates[0].content.parts[0].inline_data.data
                        if isinstance(pcm, str):
                            pcm = base64.b64decode(pcm)
                        all_pcm += pcm
                        last_exc = None
                        break
                    except Exception as chunk_exc:
                        last_exc = chunk_exc
                        logger.warning("generate_audio: chunk attempt %d failed: %s", attempt + 1, chunk_exc)
                if last_exc:
                    raise last_exc

            # MP3, not WAV: WhatsApp rejects audio/wav outright (error 63019),
            # which silently killed every podcast preview for every client.
            # Falls back to WAV only if the encoder is missing — the episode
            # still reaches the client's website, just not their WhatsApp.
            mp3 = _pcm_to_mp3(all_pcm)
            audio_bytes = mp3 if mp3 else _pcm_to_wav(all_pcm)
            return {
                "audio": base64.b64encode(audio_bytes).decode(),
                "format": "mp3" if mp3 else "wav",
                "size_kb": len(audio_bytes) // 1024,
                "engine": "gemini-tts",
                "voice": voice,
            }
        except Exception as exc:
            logger.warning("generate_audio: Gemini TTS failed (%s), falling back to gTTS", exc)

    try:
        from gtts import gTTS
        tts = gTTS(text=text[:5000], lang='en', slow=False)
        buf = io.BytesIO()
        tts.write_to_fp(buf)
        buf.seek(0)
        mp3 = buf.read()
        return {
            "audio": base64.b64encode(mp3).decode(),
            "format": "mp3",
            "size_kb": len(mp3) // 1024,
            "engine": "gtts",
            "voice": "standard",
        }
    except Exception as exc:
        logger.error("generate_audio: gTTS fallback also failed: %s", exc)
        return None
