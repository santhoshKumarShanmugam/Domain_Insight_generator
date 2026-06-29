
from flask import Flask, request, jsonify, render_template, send_from_directory
from pdf2image import convert_from_path
from PIL import Image
from werkzeug.utils import secure_filename
import os, requests, base64, re, io, socket, ipaddress
from urllib.parse import urlparse
from services.vision_llm import analyze_image
from services.video_analyzer import analyze_video as run_video_analysis
from services.quiz_llm import generate_quiz
from services import quiz_store
from config import BASE_URL

import platform

ALLOWED_TEAMS_WEBHOOK_HOST_SUFFIXES = (
    ".office.com",
    ".office365.com",
    ".teams.microsoft.com",
)

def _is_strict_allowed_teams_webhook_url(raw_url: str) -> bool:
    try:
        parsed = urlparse(raw_url)
        if parsed.scheme != "https":
            return False
        if not parsed.hostname:
            return False
        if parsed.username or parsed.password:
            return False
        if parsed.query or parsed.fragment:
            return False

        host = parsed.hostname.lower().rstrip(".")
        if not any(host.endswith(suffix) for suffix in ALLOWED_TEAMS_WEBHOOK_HOST_SUFFIXES):
            return False

        if parsed.port not in (None, 443):
            return False

        # Teams incoming webhook paths are expected to be rooted and not traversal-like.
        if not parsed.path.startswith("/"):
            return False
        if ".." in parsed.path:
            return False

        # Resolve and reject local/private/link-local/multicast/reserved IPs.
        for _, _, _, _, sockaddr in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP):
            ip = ipaddress.ip_address(sockaddr[0])
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_multicast
                or ip.is_reserved
                or ip.is_unspecified
            ):
                return False

        return True
    except Exception:
        return False


def _is_allowed_teams_webhook_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except Exception:
        return False

    if parsed.scheme != "https":
        return False
    if not parsed.hostname:
        return False
    if parsed.username or parsed.password:
        return False

    host = parsed.hostname.lower()
    return any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in ALLOWED_TEAMS_WEBHOOK_HOST_SUFFIXES)


app = Flask(__name__)
UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "uploads")

# On Windows use bundled poppler; on Linux/Docker use system-installed poppler-utils
if platform.system() == "Windows":
    POPPLER_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "poppler", "poppler-24.08.0", "Library", "bin")
else:
    POPPLER_PATH = None  # Linux: poppler-utils found via PATH

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def convert_pptx_to_images(pptx_path):
    """Convert PPTX/PPT slides to images via PowerPoint COM or LibreOffice."""
    import subprocess
    abs_pptx = os.path.abspath(pptx_path)
    pdf_path = pptx_path.rsplit('.', 1)[0] + '.pdf'
    abs_pdf = os.path.abspath(pdf_path)

    if not os.path.exists(abs_pptx):
        raise FileNotFoundError(f"File not found: {abs_pptx}")

    # Try PowerPoint COM automation via win32com (Windows + PowerPoint installed)
    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        powerpoint = win32com.client.Dispatch("PowerPoint.Application")
        powerpoint.Visible = 1
        deck = powerpoint.Presentations.Open(abs_pptx, WithWindow=False)
        deck.SaveAs(abs_pdf, 32)  # 32 = ppSaveAsPDF
        deck.Close()
        powerpoint.Quit()
        pythoncom.CoUninitialize()
        if os.path.exists(abs_pdf):
            return convert_from_path(abs_pdf, dpi=300, poppler_path=POPPLER_PATH)
    except Exception as e:
        print(f"[PPTX] PowerPoint COM failed: {e}")
        try:
            powerpoint.Quit()
        except Exception:
            pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass

    # Try LibreOffice conversion (pptx/ppt -> pdf -> images)
    try:
        subprocess.run([
            'soffice', '--headless', '--convert-to', 'pdf',
            '--outdir', os.path.dirname(abs_pptx) or '.', abs_pptx
        ], check=True, timeout=120, capture_output=True)
        if os.path.exists(abs_pdf):
            return convert_from_path(abs_pdf, dpi=300, poppler_path=POPPLER_PATH)
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        pass

    raise RuntimeError("Cannot convert PPTX. Please install LibreOffice or Microsoft PowerPoint.")

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/uploads/<path:filename>")
def serve_upload(filename):
    return send_from_directory(os.path.abspath(UPLOAD_FOLDER), filename)

@app.route("/convert", methods=["POST"])
def convert():
    file = request.files['pdf']
    filename = secure_filename(file.filename or "")
    if not filename:
        return jsonify({"error": "Invalid filename"}), 400
    file_path = os.path.join(UPLOAD_FOLDER, filename)
    file.save(file_path)

    if not os.path.exists(file_path):
        return jsonify({"error": "File upload failed"}), 500

    ext = filename.rsplit('.', 1)[-1].lower()
    try:
        if ext in ('pptx', 'ppt'):
            images = convert_pptx_to_images(file_path)
        else:
            images = convert_from_path(file_path, dpi=300, poppler_path=POPPLER_PATH)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    pages = []

    for i, img in enumerate(images):
        img_name = f"page_{i+1}.png"
        img_path = os.path.join(UPLOAD_FOLDER, img_name)
        img.save(img_path)
        pages.append({"page": i + 1, "image_url": f"/uploads/{img_name}"})

    return jsonify(pages)

@app.route("/analyze", methods=["POST"])
def analyze():
    data = request.get_json()
    selected_pages = data.get("pages", [])
    exposure_level = data.get("exposure_level", "")
    story_mode = data.get("story_mode", False)
    insights = []
    upload_root = os.path.realpath(UPLOAD_FOLDER)

    for page_no in selected_pages:
        try:
            page_num = int(page_no)
            if page_num < 1:
                continue
        except (TypeError, ValueError):
            continue

        img_filename = f"page_{page_num}.png"
        img_path = os.path.realpath(os.path.join(upload_root, img_filename))
        if os.path.commonpath([upload_root, img_path]) != upload_root:
            continue

        if os.path.exists(img_path):
            result = analyze_image(img_path, page_num, exposure_level, story_mode)
            insights.append(result)

    return jsonify(insights)

@app.route("/reset", methods=["POST"])
def reset():
    for filename in os.listdir(UPLOAD_FOLDER):
        filepath = os.path.join(UPLOAD_FOLDER, filename)
        if os.path.isfile(filepath):
            os.remove(filepath)
    return jsonify({"status": "ok"})

@app.route("/post-to-teams", methods=["POST"])
def post_to_teams():
    data = request.get_json()
    webhook_url = data.get("webhook_url", "")
    title = data.get("title", "Slide Insight")
    page = data.get("page")
    insight = data.get("insight", "")

    if not webhook_url:
        return jsonify({"status": "error", "error": "Webhook URL is required"}), 400

    try:
        page_num = int(page)
        if page_num < 0:
            raise ValueError()
    except (TypeError, ValueError):
        return jsonify({"status": "error", "error": "Invalid page value"}), 400

    # Encode the slide image as high-quality JPEG for the Teams card
    img_path = os.path.join(UPLOAD_FOLDER, f"page_{page_num}.png")
    image_section = {}
    if os.path.exists(img_path):
        img = Image.open(img_path)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=95)
        img_b64 = base64.b64encode(buf.getvalue()).decode()
        image_section = {
            "type": "Image",
            "url": f"data:image/jpeg;base64,{img_b64}",
            "size": "Stretch",
            "width": "600px"
        }

    # Convert markdown insight into clean Adaptive Card body blocks
    def markdown_to_card_blocks(text):
        """Convert markdown text to well-structured Adaptive Card elements."""
        if not isinstance(text, str):
            text = str(text)

        # Normalize escaped newlines from LLM output
        text = text.replace('\\n', '\n')

        # Remove <think>...</think> blocks the LLM sometimes emits
        text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)

        blocks = []
        lines = text.split('\n')
        paragraph_lines = []
        bullet_buffer = []

        def _clean_inline(s):
            """Keep **bold** for Adaptive Card markdown but strip other artifacts."""
            # Adaptive Cards support **bold** and _italic_ natively in text
            # Only strip backticks and raw HTML
            s = re.sub(r'`(.+?)`', r'\1', s)
            s = re.sub(r'<[^>]+>', '', s)
            # Clean up leftover markdown separators like --- or ===
            if re.match(r'^[-=✔✅]{2,}\s*$', s.strip()):
                return ''
            return s.strip()

        def flush_bullets():
            if not bullet_buffer:
                return
            # Group bullets in a container for visual cohesion
            bullet_blocks = []
            for b in bullet_buffer:
                bullet_blocks.append({
                    "type": "TextBlock",
                    "text": f"•  {b}",
                    "wrap": True,
                    "size": "Medium",
                    "spacing": "Small"
                })
            blocks.append({
                "type": "Container",
                "style": "default",
                "spacing": "Small",
                "items": bullet_blocks
            })
            bullet_buffer.clear()

        def flush_paragraph():
            if not paragraph_lines:
                return
            flush_bullets()
            merged = ' '.join(paragraph_lines).strip()
            merged = _clean_inline(merged)
            if merged:
                blocks.append({
                    "type": "TextBlock",
                    "text": merged,
                    "wrap": True,
                    "size": "Medium",
                    "spacing": "Small"
                })
            paragraph_lines.clear()

        for line in lines:
            stripped = line.strip()

            # Skip empty / whitespace-only lines
            if not stripped:
                flush_paragraph()
                flush_bullets()
                continue

            # --- Headings ---
            if stripped.startswith('### '):
                flush_paragraph()
                flush_bullets()
                heading = _clean_inline(stripped.lstrip('#').strip())
                if heading:
                    blocks.append({
                        "type": "TextBlock",
                        "text": f"**{heading}**",
                        "weight": "Bolder",
                        "size": "Medium",
                        "spacing": "Medium",
                        "color": "Accent",
                        "wrap": True
                    })
            elif stripped.startswith('## '):
                flush_paragraph()
                flush_bullets()
                heading = _clean_inline(stripped.lstrip('#').strip())
                if heading:
                    # Add a separator line before major sections
                    blocks.append({
                        "type": "ColumnSet",
                        "spacing": "Medium",
                        "separator": True,
                        "columns": []
                    })
                    blocks.append({
                        "type": "TextBlock",
                        "text": f"**{heading}**",
                        "weight": "Bolder",
                        "size": "Large",
                        "spacing": "Small",
                        "color": "Accent",
                        "wrap": True
                    })
            elif stripped.startswith('# '):
                flush_paragraph()
                flush_bullets()
                heading = _clean_inline(stripped.lstrip('#').strip())
                if heading:
                    blocks.append({
                        "type": "TextBlock",
                        "text": f"**{heading}**",
                        "weight": "Bolder",
                        "size": "ExtraLarge",
                        "spacing": "Large",
                        "color": "Accent",
                        "wrap": True
                    })

            # --- Bullet points ---
            elif stripped.startswith('- ') or stripped.startswith('* ') or stripped.startswith('✔') or stripped.startswith('✅'):
                flush_paragraph()
                bullet_text = re.sub(r'^[-*✔✅]\s*', '', stripped).strip()
                bullet_text = _clean_inline(bullet_text)
                if bullet_text:
                    bullet_buffer.append(bullet_text)

            # --- Numbered list ---
            elif re.match(r'^\d+[\.\)]\s', stripped):
                flush_paragraph()
                flush_bullets()
                clean = _clean_inline(stripped)
                if clean:
                    blocks.append({
                        "type": "TextBlock",
                        "text": clean,
                        "wrap": True,
                        "size": "Medium",
                        "spacing": "Small"
                    })

            # --- Horizontal rules / separators ---
            elif re.match(r'^[-─═]{3,}$', stripped):
                flush_paragraph()
                flush_bullets()
                blocks.append({
                    "type": "ColumnSet",
                    "spacing": "Medium",
                    "separator": True,
                    "columns": []
                })

            # --- Regular paragraph text ---
            else:
                flush_bullets()
                paragraph_lines.append(stripped)

        flush_paragraph()
        flush_bullets()
        return blocks

    insight_text = insight if isinstance(insight, str) else str(insight)
    content_blocks = markdown_to_card_blocks(insight_text)

    # Build Adaptive Card payload for Teams — structured layout
    body = [
        # Title banner
        {
            "type": "Container",
            "style": "accent",
            "bleed": True,
            "items": [
                {
                    "type": "TextBlock",
                    "text": title,
                    "weight": "Bolder",
                    "size": "Large",
                    "color": "Light",
                    "wrap": True
                }
            ],
            "padding": "Default"
        }
    ]

    if image_section:
        body.append({
            "type": "Container",
            "spacing": "Medium",
            "items": [image_section]
        })

    # Wrap all content blocks in a padded container
    if content_blocks:
        body.append({
            "type": "Container",
            "spacing": "Medium",
            "items": content_blocks
        })

    card_payload = {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "msteams": {"width": "Full"},
                    "body": body
                }
            }
        ]
    }

    try:
        resp = requests.post(webhook_url, json=card_payload, timeout=15, verify=False)
        if resp.status_code in (200, 202):
            return jsonify({"status": "ok"})
        else:
            return jsonify({"status": "error", "error": f"Teams responded with {resp.status_code}: {resp.text}"}), 502
    except Exception as e:
        return jsonify({"status": "error", "error": str(e)}), 500


@app.route("/video/analyze", methods=["POST"])
def video_analyze():
    if 'video' not in request.files:
        return jsonify({"error": "No video file uploaded"}), 400

    file = request.files['video']
    filename = secure_filename(file.filename or "")
    if not filename:
        return jsonify({"error": "Invalid video filename"}), 400

    file_path = os.path.abspath(os.path.join(UPLOAD_FOLDER, filename))
    upload_root = os.path.abspath(UPLOAD_FOLDER)
    if os.path.commonpath([upload_root, file_path]) != upload_root:
        return jsonify({"error": "Invalid upload path"}), 400

    file.save(file_path)

    if not os.path.exists(file_path):
        return jsonify({"error": "Video upload failed"}), 500

    try:
        result = run_video_analysis(file_path, UPLOAD_FOLDER)
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        # Clean up uploaded video
        if os.path.exists(file_path):
            os.remove(file_path)


@app.route("/generate-quiz", methods=["POST"])
def generate_quiz_route():
    data = request.get_json() or {}
    insight = data.get("insight", "")
    num_questions = int(data.get("num_questions", 5))
    page = data.get("page")

    if isinstance(insight, dict):
        insight = insight.get("insight", "") or str(insight)

    result = generate_quiz(insight, num_questions=num_questions)
    if "error" in result:
        return jsonify({"status": "error", **result}), 502
    return jsonify({"status": "ok", "page": page, **result})


@app.route("/post-quiz-to-teams", methods=["POST"])
def post_quiz_to_teams():
    """Persist the quiz, then post a clean Adaptive Card to Teams that links to the hosted quiz page."""
    data = request.get_json() or {}
    webhook_url = data.get("webhook_url", "")
    title = data.get("title", "Slide Quiz")
    page = data.get("page")
    questions = data.get("questions", [])

    if not webhook_url:
        return jsonify({"status": "error", "error": "Webhook URL is required"}), 400
    if not _is_strict_allowed_teams_webhook_url(webhook_url):
        return jsonify({"status": "error", "error": "Invalid or untrusted webhook URL"}), 400
    if not questions:
        return jsonify({"status": "error", "error": "No questions provided"}), 400

    quiz_id = quiz_store.create_quiz(title=title, page=page, questions=questions)
    take_url = f"{BASE_URL}/quiz/{quiz_id}"
    results_url = f"{BASE_URL}/quiz/{quiz_id}/results"

    body = [
        {
            "type": "Container",
            "style": "accent",
            "bleed": True,
            "items": [
                {
                    "type": "TextBlock",
                    "text": f"📝 {title}",
                    "weight": "Bolder",
                    "size": "ExtraLarge",
                    "color": "Light",
                    "wrap": True,
                },
                {
                    "type": "TextBlock",
                    "text": f"Slide {page} • {len(questions)} questions • Multiple Choice",
                    "color": "Light",
                    "isSubtle": True,
                    "spacing": "None",
                    "wrap": True,
                },
            ],
        },
        {
            "type": "TextBlock",
            "text": "Click the button below to open the quiz in your browser. Your score is shown immediately after you submit.",
            "wrap": True,
            "spacing": "Medium",
        },
        {
            "type": "FactSet",
            "facts": [
                {"title": "Questions:", "value": str(len(questions))},
                {"title": "Type:", "value": "Multiple Choice (single answer)"},
                {"title": "Time:", "value": "No time limit"},
            ],
        },
    ]

    actions = [
        {"type": "Action.OpenUrl", "title": "🚀 Take the Quiz", "url": take_url},
        {"type": "Action.OpenUrl", "title": "📊 View Results (owner)", "url": results_url},
    ]

    card_payload = {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "msteams": {"width": "Full"},
                    "body": body,
                    "actions": actions,
                },
            }
        ],
    }

    try:
        resp = requests.post(webhook_url, json=card_payload, timeout=15, verify=True)
        if resp.status_code in (200, 202):
            return jsonify({"status": "ok", "quiz_id": quiz_id, "take_url": take_url, "results_url": results_url})
        return jsonify({"status": "error", "error": f"Teams responded with {resp.status_code}: {resp.text}"}), 502
    except Exception as e:
        return jsonify({"status": "error", "error": str(e)}), 500


# ===================== Hosted Quiz Pages =====================

@app.route("/quiz/<quiz_id>", methods=["GET"])
def quiz_take_page(quiz_id):
    quiz = quiz_store.get_quiz(quiz_id)
    if not quiz:
        return render_template("quiz_not_found.html"), 404
    # Strip answer key before rendering for the participant
    safe_questions = [
        {"question": q["question"], "options": q["options"]}
        for q in quiz["questions"]
    ]
    return render_template(
        "quiz.html",
        quiz_id=quiz_id,
        title=quiz["title"],
        page=quiz.get("page"),
        questions=safe_questions,
    )


@app.route("/quiz/<quiz_id>/submit", methods=["POST"])
def quiz_submit(quiz_id):
    payload = request.get_json() or {}
    name = payload.get("name", "")
    answers = payload.get("answers", {}) or {}
    result = quiz_store.add_response(quiz_id, name=name, answers=answers)
    if not result:
        return jsonify({"status": "error", "error": "Quiz not found"}), 404
    return jsonify({"status": "ok", "result": result})


@app.route("/quiz/<quiz_id>/results", methods=["GET"])
def quiz_results_page(quiz_id):
    metrics = quiz_store.quiz_metrics(quiz_id)
    if not metrics:
        return render_template("quiz_not_found.html"), 404
    return render_template("quiz_results.html", m=metrics)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
