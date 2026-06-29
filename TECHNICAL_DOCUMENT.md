# Vision Insights — Technical Design Document

**Version:** 1.0  
**Date:** April 22, 2026  
**Project:** Vision Insights — AI-Powered Document & Video Analysis Platform

---

## 1. Executive Summary

Vision Insights is a web-based application that enables users to upload PDF/PPTX documents or video files and receive AI-powered summaries and explanations. It is purpose-built for **IT professionals in the energy sector** who need to understand petroleum engineering visuals (wellbore schematics, drilling components, earth layers) without deep domain expertise.

The platform has two primary modules:

| Module | Input | Output |
|--------|-------|--------|
| **PDF / PPTX** | Slide documents | Per-slide structured insights (Knowledge Nuggets + Daily Digest) |
| **Video** | Video files (MP4, MKV, AVI, MOV) | Transcript + structured summary |

---

## 2. Architecture Overview

```
┌─────────────────────────────────────────────────────────────┐
│                      BROWSER (Frontend)                     │
│   index.html  ·  styles.css  ·  Vanilla JS                 │
│   Tabs: PDF/PPTX | Video                                   │
└───────────────────────┬─────────────────────────────────────┘
                        │  HTTP (fetch API)
                        ▼
┌─────────────────────────────────────────────────────────────┐
│                  FLASK SERVER  (app.py)                      │
│                                                             │
│   Routes:                                                   │
│   GET  /               → Serve UI                           │
│   POST /convert        → PDF/PPTX → images                 │
│   POST /analyze        → Images → Vision LLM insights      │
│   POST /video/analyze  → Video → transcript → summary      │
│   POST /post-to-teams  → Insight → Teams Adaptive Card     │
│   POST /reset          → Clear uploads                     │
│   GET  /uploads/<file> → Serve converted assets             │
└──────┬──────────────────────────────┬───────────────────────┘
       │                              │
       ▼                              ▼
┌──────────────┐            ┌──────────────────┐
│ vision_llm   │            │ video_analyzer   │
│ .py          │            │ .py              │
│              │            │                  │
│ Qwen3-VL-8B │            │ ffmpeg (audio)   │
│ (Image+Text) │            │ Whisper v3 Turbo │
│              │            │ Qwen3-32B (LLM)  │
└──────┬───────┘            └───────┬──────────┘
       │                            │
       ▼                            ▼
┌─────────────────────────────────────────────────────────────┐
│              HuggingFace Inference API                       │
│  https://router.huggingface.co                              │
│                                                             │
│  • /v1/chat/completions  (Vision LLM + Text LLM)           │
│  • /hf-inference/models/openai/whisper-large-v3-turbo       │
└─────────────────────────────────────────────────────────────┘
```

**Technology Stack:**

| Layer | Technology |
|-------|-----------|
| Frontend | HTML5, CSS3 (custom properties), Vanilla JavaScript |
| Backend | Python 3, Flask |
| PDF Rendering | pdf2image + Poppler |
| PPTX Conversion | win32com (PowerPoint COM) / LibreOffice fallback |
| Audio Extraction | ffmpeg 8.1 |
| Speech-to-Text | OpenAI Whisper Large v3 Turbo (via HuggingFace) |
| Vision LLM | Qwen/Qwen3-VL-8B-Instruct (via HuggingFace) |
| Text LLM | Qwen/Qwen3-32B (via HuggingFace) |
| Teams Integration | Microsoft Teams Incoming Webhook + Adaptive Cards |

---

## 3. Directory Structure

```
pdf_vision_insights_project/
├── backend/
│   ├── app.py                      # Flask application & routes
│   ├── config.py                   # API keys & configuration
│   ├── services/
│   │   ├── vision_llm.py          # Image analysis (Vision-Language Model)
│   │   └── video_analyzer.py      # Video transcription & summarization
│   ├── templates/
│   │   └── index.html             # Single-page frontend
│   └── static/
│       └── styles.css             # Design system & responsive styles
├── poppler/
│   └── poppler-24.08.0/
│       └── Library/bin/           # Poppler binaries for PDF rendering
├── uploads/                        # Temporary file storage (runtime)
└── README.md
```

---

## 4. Module Specifications

### 4.1 PDF / PPTX Analysis Pipeline

```
User uploads .pdf / .pptx / .ppt
         │
         ▼
   ┌─ Is PPTX/PPT? ──┐
   │ YES              │ NO (PDF)
   ▼                  ▼
 PowerPoint COM    pdf2image
 → export as PDF   + Poppler
 → pdf2image        (300 DPI)
   (300 DPI)          │
   │                  │
   └──────┬───────────┘
          ▼
   Save each page as page_N.png
   in uploads/ folder
          │
          ▼
   Return JSON: [{page: 1, image_url: "/uploads/page_1.png"}, ...]
          │
          ▼
   User selects pages + sets Exposure Level + Story Mode
          │
          ▼
   For each selected page:
     ├─ Compress image (max 1024×1024, JPEG q80)
     ├─ Encode to base64
     ├─ Select prompt (Standard or Story)
     ├─ Replace {{EXPOSURE_LEVEL}} placeholder
     └─ POST to Qwen3-VL-8B-Instruct
          │
          ▼
   Return per-page insights as formatted Markdown
```

**Image Compression:** Images are resized to fit within 1024×1024 pixels (maintaining aspect ratio) and re-encoded as JPEG at quality 80 to reduce API payload size.

**Prompt Templates:**

| Mode | Persona | Output Format |
|------|---------|---------------|
| Standard | Domain Bridge Specialist (25+ yr petroleum engineer) | Section 1: Knowledge Nuggets (3-5 bullets) + Section 2: Daily Digest (What / Why / Data) |
| Story | Master Storyteller + Domain Specialist | The Story (Opening → Journey → Twist → IT Connection) + Key Takeaways |

**Exposure Levels:** Beginner (conceptual, no jargon) · Intermediate (light technical terms) · Expert (concise, no oversimplification)

**Anti-Hallucination Rules (enforced in prompt):**
- Only describe what is visually present or explicitly labeled
- Never infer components, materials, dimensions, or operating conditions not shown
- State "This is not indicated in the image" when information is absent

### 4.2 Video Analysis Pipeline

```
User uploads video file (MP4, MKV, AVI, MOV)
         │
         ▼
   ffmpeg: extract audio
   → WAV format, 16 kHz, mono, PCM_S16LE
         │
         ▼
   POST audio bytes to Whisper Large v3 Turbo
   → Returns transcript text
         │
         ▼
   POST transcript to Qwen3-32B with summary prompt
   → Returns structured summary
         │
         ▼
   Return JSON: { transcript: "...", summary: "..." }
   Cleanup: remove temp audio & video files
```

**Summary Output Format:**
- **Overview** — 2-3 sentence high-level summary
- **Key Points** — Bullet-point facts, decisions, insights
- **Action Items / Takeaways** — Next steps or "No explicit action items mentioned"

**Models Used:**

| Task | Model | Endpoint | Max Tokens |
|------|-------|----------|------------|
| Image Analysis | Qwen/Qwen3-VL-8B-Instruct | /v1/chat/completions | 1024 |
| Video Transcription | openai/whisper-large-v3-turbo | /hf-inference/models/... | N/A |
| Video Summarization | Qwen/Qwen3-32B | /v1/chat/completions | 1536 |

### 4.3 Microsoft Teams Integration

Insights can be posted to Teams channels via Incoming Webhooks using **Adaptive Cards v1.4**.

**Card Structure:**
1. Title TextBlock (ExtraLarge, Attention color)
2. Slide image (base64-encoded JPEG, 600px width)
3. Insight content blocks (headings, bullets, numbered lists, paragraphs)

**Markdown-to-Card Conversion:**
- `## Heading` → TextBlock (Bolder, Accent color)
- `- bullet` → TextBlock with `•` prefix
- `1. item` → TextBlock (preserves numbering)
- Paragraphs → TextBlock (wrap: true)
- Bold/italic/backtick markdown artifacts are stripped

---

## 5. API Routes Reference

### `GET /`
Serves the single-page application.

### `POST /convert`
| Field | Type | Description |
|-------|------|-------------|
| `pdf` | File (multipart) | PDF, PPTX, or PPT file |

**Response:** `200 OK`
```json
[
  { "page": 1, "image_url": "/uploads/page_1.png" },
  { "page": 2, "image_url": "/uploads/page_2.png" }
]
```

### `POST /analyze`
| Field | Type | Description |
|-------|------|-------------|
| `pages` | int[] | Page numbers to analyze |
| `exposure_level` | string | "Beginner" / "Intermediate" / "Expert" |
| `story_mode` | bool | Enable narrative mode |

**Response:** `200 OK`
```json
[
  { "page": 1, "insight": "## Section 1: Knowledge Nuggets\n..." }
]
```

### `POST /video/analyze`
| Field | Type | Description |
|-------|------|-------------|
| `video` | File (multipart) | Video file (MP4, MKV, AVI, MOV) |

**Response:** `200 OK`
```json
{
  "transcript": "Full transcript text...",
  "summary": "## Overview\n..."
}
```

### `POST /post-to-teams`
| Field | Type | Description |
|-------|------|-------------|
| `webhook_url` | string | Teams Incoming Webhook URL |
| `channel` | string | Channel name (informational) |
| `title` | string | Card title |
| `page` | int | Slide number |
| `insight` | string | Insight text (markdown) |

**Response:** `200 OK` → `{"status": "ok"}`

### `POST /reset`
Clears all files in the uploads directory.

**Response:** `200 OK` → `{"status": "ok"}`

---

## 6. Frontend Design System

### 6.1 Design Tokens

| Token | Value | Usage |
|-------|-------|-------|
| `--primary` | `#4f46e5` | Buttons, active states, accents |
| `--primary-hover` | `#4338ca` | Button hover state |
| `--primary-light` | `#eef2ff` | Light accent backgrounds |
| `--bg` | `#f8fafc` | Page background |
| `--surface` | `#ffffff` | Cards, modals, inputs |
| `--text` | `#1e293b` | Primary text |
| `--text-secondary` | `#64748b` | Labels, descriptions |
| `--text-muted` | `#94a3b8` | Hints, disabled text |
| `--border` | `#e2e8f0` | Input borders, dividers |
| `--danger` | `#ef4444` | Destructive actions |
| `--teams-color` | `#6264a7` | Teams-branded elements |

### 6.2 Typography

- **Font:** Inter (Google Fonts) with system fallbacks
- **Base size:** 15px, line-height 1.6
- **Hierarchy:** h1=26px/700 · h2=18px/600 · h3=16px/600 · body=15px/400 · small=13px
- **Smoothing:** `-webkit-font-smoothing: antialiased`

### 6.3 Layout

- **Container:** 65% viewport width, max 1200px, centered
- **Slide Grid:** CSS Grid, `auto-fill`, `minmax(200px, 1fr)`
- **Cards:** 10px / 14px border-radius, layered shadow elevation

### 6.4 Animations

| Animation | Duration | Trigger | Usage |
|-----------|----------|---------|-------|
| `pulse` | 1.8s loop | Loading states | Progress indicators |
| `fadeIn` | 0.2s | Mount | Modals, lightbox backdrop |
| `scaleIn` | 0.25s | Mount | Modal/lightbox content |
| `slideUp` | 0.5s | Mount | Result cards |
| `spin` | 0.8s loop | Loading | Video spinner |
| Card stagger | 70ms/card | After upload | Slide card entrance |
| Result stagger | 120ms/card | After analysis | Result card entrance |
| Hover lift | 0.25s | Hover | Buttons (-1px), cards (-4px) |

### 6.5 Responsive Breakpoints

| Breakpoint | Target | Container Width | Grid Min |
|------------|--------|-----------------|----------|
| ≥ 1367px | Desktop | 65% | 200px |
| ≤ 1366px | Laptop | 78% | 200px |
| ≤ 1024px | Tablet landscape | 90% | 180px |
| ≤ 768px | Tablet portrait | 95% | 150px |
| ≤ 480px | Mobile | 100% | 2-col fixed |

---

## 7. Dependencies

### Python Packages

| Package | Purpose |
|---------|---------|
| Flask | Web framework |
| pdf2image | PDF page → PIL Image conversion |
| Pillow (PIL) | Image manipulation and compression |
| requests | HTTP client for HuggingFace APIs |
| pywin32 (win32com) | PowerPoint COM automation (Windows) |
| pythoncom | COM thread initialization |
| urllib3 | SSL warning suppression |

### System Dependencies

| Tool | Version | Purpose |
|------|---------|---------|
| Poppler | 24.08.0 | PDF rendering engine (bundled) |
| ffmpeg | 8.1 | Video → audio extraction |
| PowerPoint | Office 16+ | PPTX → PDF conversion (optional) |
| LibreOffice | Any | PPTX → PDF fallback (optional) |

### External APIs

| Service | Provider | Model |
|---------|----------|-------|
| Vision-Language Analysis | HuggingFace | Qwen/Qwen3-VL-8B-Instruct |
| Speech-to-Text | HuggingFace | openai/whisper-large-v3-turbo |
| Text Summarization | HuggingFace | Qwen/Qwen3-32B |

---

## 8. Deployment & Configuration

### 8.1 Prerequisites

- Python 3.9+
- ffmpeg installed and on PATH
- Microsoft PowerPoint or LibreOffice (for PPTX conversion)
- HuggingFace API key with Inference API access

### 8.2 Configuration

All configuration is in `backend/config.py`:

```python
HF_API_KEY = "hf_..."   # HuggingFace API key
```

Path configuration is auto-derived in `app.py`:
- `UPLOAD_FOLDER` → `<project_root>/uploads/`
- `POPPLER_PATH` → `<project_root>/poppler/poppler-24.08.0/Library/bin/`

### 8.3 Running the Application

```bash
cd backend
python app.py
```

The server starts on `http://127.0.0.1:5000` in debug mode.

---

## 9. Security Considerations

| Area | Implementation |
|------|---------------|
| File Uploads | Files saved to isolated `uploads/` directory; video files cleaned up after processing |
| API Keys | Stored in `config.py` (should be migrated to environment variables for production) |
| SSL Verification | Disabled for HuggingFace calls (`verify=False`) — acceptable for internal use; enable for production |
| XSS Prevention | `escapeHtml()` function in frontend for user-generated content |
| Input Validation | File extension checks on upload; field presence validation on API routes |
| CORS | Not configured (same-origin only — appropriate for single-server deployment) |

### Recommended Production Hardening
- Move `HF_API_KEY` to environment variables
- Enable SSL verification on API calls
- Add file size limits to Flask (`MAX_CONTENT_LENGTH`)
- Add rate limiting to API routes
- Serve static files via a reverse proxy (nginx)

---

## 10. Data Flow Diagrams

### 10.1 PDF/PPTX Flow

```
[User] → upload .pdf/.pptx → [Flask /convert]
    → pdf2image/win32com → page_N.png → [uploads/]
    → JSON response → [UI renders slide grid]

[User] → select pages + params → [Flask /analyze]
    → compress + encode images → [HuggingFace Vision LLM]
    → markdown insights → [UI renders result cards]

[User] → click "Post to Teams" → [Flask /post-to-teams]
    → build Adaptive Card JSON → [Teams Webhook]
    → success/failure → [UI alert]
```

### 10.2 Video Flow

```
[User] → upload video → [Flask /video/analyze]
    → ffmpeg extract audio (WAV 16kHz) → [temp_audio.wav]
    → POST audio bytes → [HuggingFace Whisper] → transcript
    → POST transcript → [HuggingFace Qwen3-32B] → summary
    → cleanup temp files
    → JSON { transcript, summary } → [UI renders summary card]
```

---

*Document generated for Vision Insights v1.0 — April 2026*
