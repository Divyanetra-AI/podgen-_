from fastapi import FastAPI, HTTPException, Header, Depends, Form
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List
import google.generativeai as genai
from dotenv import load_dotenv
import os, json, secrets, io, base64, re
from datetime import datetime, timezone

load_dotenv()

app = FastAPI(title="ContentAI")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ADMIN_USER   = os.getenv("ADMIN_USER",   "admin")
ADMIN_PASS   = os.getenv("ADMIN_PASS",   "admin123")
SERVER_KEY   = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

TWILIO_SID      = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_TOKEN    = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM     = os.getenv("TWILIO_WHATSAPP_FROM", "")   # whatsapp:+918796289594
TWILIO_TMPL_SID = os.getenv("TWILIO_TEMPLATE_SID", "")    # HXdcd27a...
TWILIO_SMS_FROM = os.getenv("TWILIO_SMS_FROM", "")

META_WA_TOKEN    = os.getenv("META_WA_TOKEN", "")
META_WA_PHONE_ID = os.getenv("META_WA_PHONE_ID", "")
META_WA_TEMPLATE = os.getenv("META_WA_TEMPLATE", "hello_world")

sessions: dict = {}   # token → session dict
approvals: dict = {}  # approval_id → record


# ── Models ─────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    username: str
    password: str

class SaveSettingsRequest(BaseModel):
    website_name: str
    api_key: Optional[str] = None

class BlogRequest(BaseModel):
    website_name: str
    topic: str
    keywords:   Optional[str] = ""
    tone:       str = "professional"
    word_count: int = 1000
    api_key:    Optional[str] = None

class PodcastRequest(BaseModel):
    website_name:     str
    topic:            str
    duration_minutes: int = 10
    blog_content:     Optional[str] = ""
    api_key:          Optional[str] = None

class TopicSuggestRequest(BaseModel):
    website_name: str
    api_key:      Optional[str] = None

class WhatsAppRequest(BaseModel):
    to_number:    str            # recipient's number, e.g. +91XXXXXXXXXX
    blog_title:   str
    blog_desc:    str
    blog_slug:    str
    read_time:    Optional[str] = ""
    tags:         Optional[List[str]] = []


# ── Helpers ────────────────────────────────────────────────────────────────

def verify_session(authorization: Optional[str] = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")
    token = authorization[7:]
    if token not in sessions:
        raise HTTPException(status_code=401, detail="Session expired — please log in again")
    return sessions[token]


def get_model(req_key: Optional[str], session: dict):
    key = req_key or session.get("api_key") or SERVER_KEY
    if not key:
        raise HTTPException(
            status_code=400,
            detail="Gemini API key required. Enter it in Setup or add GEMINI_API_KEY to .env"
        )
    genai.configure(api_key=key)
    return genai.GenerativeModel(GEMINI_MODEL)


def parse_json_response(text: str) -> dict:
    text = text.strip()
    for fence in ("```json", "```JSON", "```"):
        if text.startswith(fence):
            text = text[len(fence):].strip()
            if text.endswith("```"):
                text = text[:-3].strip()
            break
    return json.loads(text)


# ── Routes ─────────────────────────────────────────────────────────────────

@app.get("/api/status")
async def status():
    return {"ok": True, "has_api_key": bool(SERVER_KEY)}


@app.post("/api/login")
async def login(req: LoginRequest):
    if req.username.strip() == ADMIN_USER and req.password == ADMIN_PASS:
        token = secrets.token_hex(32)
        sessions[token] = {"username": req.username.strip()}
        return {"success": True, "token": token, "has_api_key": bool(SERVER_KEY)}
    raise HTTPException(status_code=401, detail="Invalid username or password")


@app.post("/api/save-settings")
async def save_settings(req: SaveSettingsRequest, session: dict = Depends(verify_session)):
    session["website_name"] = req.website_name
    if req.api_key:
        session["api_key"] = req.api_key
    return {"success": True}


@app.post("/api/suggest/topics")
async def suggest_topics(req: TopicSuggestRequest, session: dict = Depends(verify_session)):
    model = get_model(req.api_key, session)

    prompt = f"""You are an expert content strategist for {req.website_name}.

Suggest exactly 10 high-value, SEO-driven blog topics that will attract organic traffic and engage the target audience for {req.website_name}.

Mix of: evergreen how-tos, trending industry news, comparison posts, beginner guides, and strategy pieces.

Return ONLY raw JSON (no markdown fences, no extra text):
{{
  "topics": [
    {{
      "title": "Specific, click-worthy blog post title (under 70 chars)",
      "description": "One sentence explaining the value and who this helps",
      "category": "One of: Tutorial, Trends, Guide, Case Study, Comparison, Tips, News, Strategy"
    }}
  ]
}}

Return exactly 10 topic objects."""

    try:
        response = model.generate_content(prompt)
        return parse_json_response(response.text)
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="Failed to parse topic suggestions")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Suggestion error: {str(e)}")


@app.post("/api/generate/blog")
async def generate_blog(req: BlogRequest, session: dict = Depends(verify_session)):
    model = get_model(req.api_key, session)

    prompt = f"""You are an expert SEO content strategist and writer for {req.website_name}.

Write a comprehensive, SEO-optimized blog post:
- Topic: {req.topic}
- Primary Keywords: {req.keywords or "identify the most impactful keywords for this topic"}
- Tone: {req.tone}
- Target Length: ~{req.word_count} words
- Brand: {req.website_name}

Return ONLY raw JSON (no markdown fences, no extra text) matching this schema:
{{
  "meta_title": "60-char max SEO title with primary keyword near the start",
  "meta_description": "155-160 char meta description with primary keyword and clear value prop",
  "slug": "lowercase-hyphenated-url-slug",
  "focus_keyword": "primary keyword phrase",
  "secondary_keywords": ["kw1", "kw2", "kw3", "kw4", "kw5"],
  "estimated_read_time": "X min read",
  "blog_content": "Full markdown. Use # H1, ## H2, ### H3. Compelling intro, 4-6 b                                                                                                                                                                                          ody sections, practical examples, stats, actionable tips in lists, strong conclusion with CTA. Target {req.word_count} words.",
  "tags": ["tag1", "tag2", "tag3", "tag4", "tag5"],
  "seo_score_tips": ["Specific SEO tip 1", "tip 2", "tip 3"],
  "social_snippet": "Engaging 1-2 sentence excerpt for social sharing"
}}"""

    try:
        response = model.generate_content(prompt)
        return parse_json_response(response.text)
    except json.JSONDecodeError:
        return {
            "meta_title": req.topic[:60],
            "meta_description": f"Read about {req.topic} on {req.website_name}",
            "slug": req.topic.lower().replace(" ", "-"),
            "focus_keyword": req.topic,
            "secondary_keywords": [],
            "estimated_read_time": f"{req.word_count // 200} min read",
            "blog_content": response.text,
            "tags": [],
            "seo_score_tips": [],
            "social_snippet": "",
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Generation error: {str(e)}")


@app.post("/api/generate/podcast")
async def generate_podcast(req: PodcastRequest, session: dict = Depends(verify_session)):
    model = get_model(req.api_key, session)

    blog_ref = (
        f"\n\nSOURCE CONTENT TO ADAPT INTO THIS EPISODE:\n{req.blog_content[:3000]}"
        if req.blog_content else ""
    )
    target_words = req.duration_minutes * 140  # ~140 wpm average speaking pace

    prompt = f"""You are a professional podcast scriptwriter for {req.website_name}.
Create a production-ready podcast script that sounds completely natural and human when spoken aloud.
{blog_ref}

Requirements:
- Topic: {req.topic}
- Duration: {req.duration_minutes} minutes (~{target_words} spoken words)
- Brand: {req.website_name}

Return ONLY raw JSON (no markdown fences, no extra text):
{{
  "episode_title": "Compelling episode title under 70 chars",
  "episode_description": "2-3 sentence show description for podcast directories",
  "duration_estimate": "{req.duration_minutes} min",
  "segments": [
    {{
      "name": "COLD OPEN",
      "duration": "~30 sec",
      "tone": "[Intriguing, mid-thought hook]",
      "script": "A gripping cold open that drops the listener into a compelling moment..."
    }},
    {{
      "name": "INTRO & OVERVIEW",
      "duration": "~1 min",
      "tone": "[Warm, energetic, welcoming]",
      "script": "Welcome to [Show by {req.website_name}]! Today we're talking about {req.topic}..."
    }},
    {{
      "name": "CONTEXT — WHY THIS MATTERS",
      "duration": "~{max(1, req.duration_minutes // 6)} min",
      "tone": "[Conversational, building curiosity]",
      "script": "Before we jump in, some context on why this topic matters right now..."
    }},
    {{
      "name": "DEEP DIVE — PART 1",
      "duration": "~{req.duration_minutes // 3} min",
      "tone": "[Focused, informative but conversational]",
      "script": "Alright, let's start with the fundamentals here..."
    }},
    {{
      "name": "DEEP DIVE — PART 2",
      "duration": "~{req.duration_minutes // 3} min",
      "tone": "[Enthusiastic, story-driven]",
      "script": "Now here's where it gets really interesting..."
    }},
    {{
      "name": "PRACTICAL TAKEAWAYS",
      "duration": "~2 min",
      "tone": "[Clear, actionable, energized]",
      "script": "Alright, let's make this actionable. Here's what I want you to walk away with..."
    }},
    {{
      "name": "OUTRO & CALL TO ACTION",
      "duration": "~1 min",
      "tone": "[Warm, grateful, inviting]",
      "script": "That's a wrap on today's episode! If this was valuable, please [subscribe/share]..."
    }}
  ],
  "show_notes": "## Show Notes\\n\\n**Episode:** [Title]\\n**Duration:** {req.duration_minutes} min\\n\\n### Key Points\\n- Point 1\\n- Point 2\\n- Point 3\\n\\n### Timestamps\\n[00:00] Cold Open\\n[00:30] Intro\\n[01:30] Context\\n...",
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

    try:
        response = model.generate_content(prompt)
        return parse_json_response(response.text)
    except json.JSONDecodeError:
        return {
            "episode_title": req.topic,
            "episode_description": f"Episode about {req.topic} from {req.website_name}",
            "duration_estimate": f"{req.duration_minutes} min",
            "segments": [{"name": "FULL SCRIPT", "duration": f"{req.duration_minutes} min", "tone": "", "script": response.text}],
            "show_notes": "",
            "social_media": {"twitter": "", "linkedin": "", "instagram": ""},
            "seo_keywords": [],
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Generation error: {str(e)}")


class AudioRequest(BaseModel):
    script_text: str
    voice: str = "Kore"


def _clean_for_tts(text: str) -> str:
    text = re.sub(r'\[[^\]]+\]', ', ', text)          # [pause] → natural comma pause
    text = re.sub(r'#{1,6}\s+', '', text)              # strip markdown headers
    text = re.sub(r'\*{1,2}([^*]+)\*{1,2}', r'\1', text)  # strip bold/italic
    text = re.sub(r'={3,}.*?={3,}', ' ', text, flags=re.DOTALL)
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def _chunk_text(text: str, max_chars: int = 2800) -> list:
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


@app.post("/api/generate/audio")
async def generate_audio(req: AudioRequest, session: dict = Depends(verify_session)):
    api_key = session.get("api_key") or SERVER_KEY
    text = _clean_for_tts(req.script_text)
    if not text:
        raise HTTPException(status_code=400, detail="No text to convert")

    # ── Gemini TTS (natural human voice) ──────────────────────
    if api_key:
        try:
            from google import genai as ng
            from google.genai import types as gt

            client = ng.Client(api_key=api_key)
            chunks = _chunk_text(text)
            all_pcm = b""

            for chunk in chunks[:4]:   # max 4 chunks ≈ ~10 min podcast
                resp = client.models.generate_content(
                    model="gemini-2.5-flash-preview-tts",
                    contents=chunk,
                    config=gt.GenerateContentConfig(
                        response_modalities=["AUDIO"],
                        speech_config=gt.SpeechConfig(
                            voice_config=gt.VoiceConfig(
                                prebuilt_voice_config=gt.PrebuiltVoiceConfig(
                                    voice_name=req.voice
                                )
                            )
                        )
                    )
                )
                pcm = resp.candidates[0].content.parts[0].inline_data.data
                if isinstance(pcm, str):
                    pcm = base64.b64decode(pcm)
                all_pcm += pcm

            wav = _pcm_to_wav(all_pcm)
            return {
                "audio": base64.b64encode(wav).decode(),
                "format": "wav",
                "size_kb": len(wav) // 1024,
                "engine": "gemini-tts",
                "voice": req.voice,
            }

        except Exception as e:
            # Fall through to gTTS
            print(f"[Gemini TTS] {e} — falling back to gTTS")

    # ── gTTS fallback ──────────────────────────────────────────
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
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Audio generation failed: {e}")


def _normalize_wa(number: str) -> str:
    """Ensure number has whatsapp: prefix and leading +."""
    n = number.strip().replace(" ", "")
    if not n.startswith("whatsapp:"):
        n = "whatsapp:" + (n if n.startswith("+") else "+" + n)
    return n


@app.post("/api/notify/whatsapp")
async def notify_whatsapp(req: WhatsAppRequest, _session: dict = Depends(verify_session)):
    if not all([TWILIO_SID, TWILIO_TOKEN, TWILIO_FROM]):
        raise HTTPException(
            status_code=400,
            detail="Twilio not configured. Add TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_FROM to .env"
        )
    try:
        from twilio.rest import Client
    except ImportError:
        raise HTTPException(status_code=500, detail="Twilio package not installed. Run: pip install twilio")

    approval_id = secrets.token_hex(4).upper()
    to_wa = _normalize_wa(req.to_number)
    tags_str = ", ".join(req.tags[:5]) if req.tags else "—"

    body = (
        f"✦ *ContentAI — Blog Approval Request*\n\n"
        f"📄 *{req.blog_title}*\n"
        f"⏱ {req.read_time or 'N/A'}\n\n"
        f"_{req.blog_desc}_\n\n"
        f"🏷 Tags: {tags_str}\n"
        f"🔗 Slug: /{req.blog_slug}\n\n"
        f"Reply *APPROVE* to publish\n"
        f"Reply *REJECT <reason>* to decline\n\n"
        f"Ref: #{approval_id}"
    )

    try:
        import asyncio
        client = Client(TWILIO_SID, TWILIO_TOKEN)

        # Use approved template (supports business-initiated messages)
        if TWILIO_TMPL_SID:
            msg = client.messages.create(
                from_=TWILIO_FROM,
                to=to_wa,
                content_sid=TWILIO_TMPL_SID
            )
        else:
            msg = client.messages.create(from_=TWILIO_FROM, to=to_wa, body=body)

        print(f"[WhatsApp] Message {msg.sid} created, status: {msg.status}, error: {msg.error_code}")

        # Poll up to 30s for delivery status
        for i in range(15):
            await asyncio.sleep(2)
            msg = client.messages(msg.sid).fetch()
            print(f"[WhatsApp] Poll {i+1}: status={msg.status}, error_code={msg.error_code}")
            if msg.status in ("delivered", "read", "sent"):
                break
            if msg.status in ("failed", "undelivered") or msg.error_code:
                raise Exception(f"WhatsApp delivery failed: {msg.error_code or msg.status}")

        # If still queued after 30s, return what we know
        if msg.status == "queued":
            raise Exception(f"Message stuck in queue after 30s — check Twilio Console. SID: {msg.sid}")

    except Exception as e:
        err = str(e)
        if "63016" in err:
            sender_display = TWILIO_FROM.replace("whatsapp:", "")
            raise HTTPException(status_code=422, detail=f"SESSION_REQUIRED|{sender_display}")
        if "63027" in err:
            raise HTTPException(
                status_code=422,
                detail=(
                    "WABA_NOT_CONFIGURED — Your Twilio WhatsApp number is not linked to a "
                    "WhatsApp Business Account for outbound sending. Fix: Twilio Console → "
                    "Messaging → WhatsApp Senders → click your number → "
                    "'Connect WhatsApp Business Account' and complete the Meta verification."
                )
            )
        raise HTTPException(status_code=500, detail=f"WhatsApp send failed: {err}")

    approvals[approval_id] = {
        "approval_id": approval_id,
        "to": to_wa,
        "title": req.blog_title,
        "slug": req.blog_slug,
        "status": "pending",
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "reason": "",
    }
    return {"success": True, "approval_id": approval_id}


@app.post("/api/notify/sms")
async def notify_sms(req: WhatsAppRequest, _session: dict = Depends(verify_session)):
    if not all([TWILIO_SID, TWILIO_TOKEN, TWILIO_SMS_FROM]):
        raise HTTPException(status_code=400, detail="Twilio SMS not configured. Add TWILIO_SMS_FROM to .env")
    try:
        from twilio.rest import Client
    except ImportError:
        raise HTTPException(status_code=500, detail="Twilio not installed")

    approval_id = secrets.token_hex(4).upper()
    tags_str = ", ".join(req.tags[:5]) if req.tags else "—"
    to_num = req.to_number.strip()
    if not to_num.startswith("+"):
        to_num = "+" + to_num

    body = (
        f"ContentAI — Blog Approval\n\n"
        f"Title: {req.blog_title}\n\n"
        f"{req.blog_desc}\n\n"
        f"Tags: {tags_str}\n"
        f"Ref: #{approval_id}\n\n"
        f"Reply APPROVE to publish\n"
        f"Reply REJECT reason to decline"
    )

    try:
        from twilio.rest import Client
        client = Client(TWILIO_SID, TWILIO_TOKEN)
        client.messages.create(from_=TWILIO_SMS_FROM, to=to_num, body=body)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"SMS send failed: {str(e)}")

    approvals[approval_id] = {
        "approval_id": approval_id,
        "to": to_num,
        "title": req.blog_title,
        "slug": req.blog_slug,
        "status": "pending",
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "reason": "",
    }
    return {"success": True, "approval_id": approval_id}


@app.post("/api/webhook/whatsapp", response_class=PlainTextResponse)
async def whatsapp_webhook(From: str = Form(...), Body: str = Form(...)):
    """Twilio calls this when someone messages +918796289594 on WhatsApp."""
    sender = _normalize_wa(From)
    sender_plain = From.replace("whatsapp:", "").strip()
    text = Body.strip()
    upper = text.upper()

    # Check if this is an APPROVE/REJECT reply
    match = next(
        (r for r in reversed(list(approvals.values()))
         if r["to"] == sender_plain and r["status"] == "pending"),
        None,
    )
    if match and upper.startswith("APPROVE"):
        match["status"] = "approved"
    elif match and upper.startswith("REJECT"):
        match["status"] = "rejected"
        match["reason"] = text[6:].strip()
    else:
        # Not a reply — check if there's a pending blog to send to this person
        pending = next(
            (r for r in reversed(list(approvals.values()))
             if r["to"] == sender_plain and r["status"] == "pending"),
            None,
        )
        if pending:
            # Send the pending blog approval via TwiML reply (within session — no 63016)
            if TWILIO_FROM and TWILIO_SID and TWILIO_TOKEN:
                try:
                    from twilio.rest import Client as TClient
                    tc = TClient(TWILIO_SID, TWILIO_TOKEN)
                    tc.messages.create(
                        from_=TWILIO_FROM,
                        to=_normalize_wa(sender_plain),
                        body=(
                            f"ContentAI — Blog Approval\n\n"
                            f"*{pending['title']}*\n\n"
                            f"Ref: #{pending['approval_id']}\n\n"
                            f"Reply *APPROVE* to publish\n"
                            f"Reply *REJECT reason* to decline"
                        )
                    )
                except Exception:
                    pass

    return PlainTextResponse('<?xml version="1.0"?><Response></Response>', media_type="application/xml")


@app.post("/api/webhook/sms", response_class=PlainTextResponse)
async def sms_webhook(From: str = Form(...), Body: str = Form(...)):
    """Twilio calls this when the recipient replies to the SMS."""
    sender = From.strip()
    text = Body.strip().upper()

    match = next(
        (r for r in reversed(list(approvals.values()))
         if r["to"] == sender and r["status"] == "pending"),
        None,
    )
    if match:
        if text.startswith("APPROVE"):
            match["status"] = "approved"
        elif text.startswith("REJECT"):
            match["status"] = "rejected"
            match["reason"] = Body.strip()[6:].strip()

    return PlainTextResponse("", media_type="text/plain")


@app.post("/api/whatsapp/test-send")
async def test_whatsapp_send(req: WhatsAppRequest, _session: dict = Depends(verify_session)):
    """Test endpoint to diagnose WhatsApp issues"""
    if not all([TWILIO_SID, TWILIO_TOKEN, TWILIO_FROM]):
        return {"error": "Twilio not configured"}

    try:
        from twilio.rest import Client
        import asyncio

        client = Client(TWILIO_SID, TWILIO_TOKEN)
        to_wa = _normalize_wa(req.to_number)

        test_body = f"🧪 Test Message\n\nTo: {to_wa}\nFrom: {TWILIO_FROM}\nTime: {datetime.now(timezone.utc).isoformat()}"

        msg = client.messages.create(from_=TWILIO_FROM, to=to_wa, body=test_body)
        result = {"message_sid": msg.sid, "initial_status": msg.status, "error_code": msg.error_code, "polls": []}

        for i in range(15):
            await asyncio.sleep(2)
            msg = client.messages(msg.sid).fetch()
            result["polls"].append({
                "poll": i+1,
                "status": msg.status,
                "error_code": msg.error_code,
                "error_message": msg.error_message if hasattr(msg, 'error_message') else None
            })
            if msg.status in ("delivered", "read", "sent"):
                result["final_status"] = "SUCCESS"
                break
            if msg.status in ("failed", "undelivered"):
                result["final_status"] = "FAILED"
                break

        if msg.status == "queued":
            result["final_status"] = "QUEUED_TOO_LONG"

        return result

    except Exception as e:
        return {"error": str(e), "type": type(e).__name__}


@app.get("/api/whatsapp/template-status")
async def template_status(_session: dict = Depends(verify_session)):
    if not TWILIO_TMPL_SID:
        return {"configured": False}
    import requests as req_lib
    from requests.auth import HTTPBasicAuth
    r = req_lib.get(
        f"https://content.twilio.com/v1/Content/{TWILIO_TMPL_SID}/ApprovalRequests",
        auth=HTTPBasicAuth(TWILIO_SID, TWILIO_TOKEN),
    )
    data = r.json()
    wa = data.get("whatsapp", {})
    return {
        "configured": True,
        "template_sid": TWILIO_TMPL_SID,
        "status": wa.get("status", "unknown"),
        "rejection_reason": wa.get("rejection_reason", ""),
    }


@app.get("/api/approval/{approval_id}")
async def get_approval(approval_id: str, _session: dict = Depends(verify_session)):
    record = approvals.get(approval_id.upper())
    if not record:
        raise HTTPException(status_code=404, detail="Approval not found")
    return record


@app.get("/")
async def root():
    return FileResponse("static/index.html")

app.mount("/static", StaticFiles(directory="static"), name="static")

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    print(f"\n[ContentAI] Running at http://localhost:{port}\n")
    uvicorn.run(app, host="localhost", port=port, reload=False)
