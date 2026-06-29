"""Quiz generation service.

Takes the insight text produced by the vision LLM and asks a strong text-only
LLM to generate multiple-choice questions (MCQs) in strict JSON format.
"""
import json
import re
import requests
import urllib3
from config import HF_API_KEY

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

QUIZ_MODEL_URL = "https://router.huggingface.co/v1/chat/completions"
HEADERS = {
    "Authorization": f"Bearer {HF_API_KEY}",
    "Content-Type": "application/json",
}

# A capable text model that handles structured JSON well.
# Swap to any router-supported model you prefer (e.g. Qwen2.5-72B-Instruct, Llama-3.3-70B-Instruct).
QUIZ_MODEL = "meta-llama/Llama-3.3-70B-Instruct"

QUIZ_SYSTEM_PROMPT = """You are an expert quiz designer.
Given the study material below, generate exactly {num_questions} high-quality
multiple-choice questions (MCQs) that test conceptual understanding.

Strict rules:
- Each question must have exactly 4 options labeled A, B, C, D.
- Exactly ONE option is correct.
- Questions must be answerable purely from the material provided.
- Avoid trivial wording questions; focus on concepts, relationships, and process flow.
- Provide a one-sentence explanation for the correct answer.

Return ONLY valid JSON (no prose, no markdown fences) with this exact schema:
{{
  "questions": [
    {{
      "question": "string",
      "options": {{"A": "string", "B": "string", "C": "string", "D": "string"}},
      "answer": "A" | "B" | "C" | "D",
      "explanation": "string"
    }}
  ]
}}
"""


def _extract_json(text: str) -> dict:
    """Best-effort JSON extraction from LLM output."""
    # Strip code fences if present
    text = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text.strip())
    # Find first {...} block
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if match:
        text = match.group(0)
    return json.loads(text)


def generate_quiz(insight_text: str, num_questions: int = 5) -> dict:
    """Generate MCQ quiz from insight text. Returns dict with 'questions' list."""
    if not insight_text or not insight_text.strip():
        return {"error": "No content provided to generate quiz."}

    system_prompt = QUIZ_SYSTEM_PROMPT.format(num_questions=num_questions)

    payload = {
        "model": QUIZ_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"STUDY MATERIAL:\n\n{insight_text}"},
        ],
        "max_tokens": 2048,
        "temperature": 0.4,
    }

    try:
        resp = requests.post(QUIZ_MODEL_URL, headers=HEADERS, json=payload, verify=False, timeout=90)
    except Exception as e:
        return {"error": f"Network error: {e}"}

    if resp.status_code != 200:
        return {"error": f"Quiz model HTTP {resp.status_code}: {resp.text[:300]}"}

    try:
        raw = resp.json()["choices"][0]["message"]["content"]
        parsed = _extract_json(raw)
        questions = parsed.get("questions", [])
        # Light validation
        clean = []
        for q in questions:
            if not all(k in q for k in ("question", "options", "answer")):
                continue
            if not all(opt in q["options"] for opt in ("A", "B", "C", "D")):
                continue
            if q["answer"] not in ("A", "B", "C", "D"):
                continue
            clean.append({
                "question": q["question"].strip(),
                "options": {k: q["options"][k].strip() for k in ("A", "B", "C", "D")},
                "answer": q["answer"],
                "explanation": q.get("explanation", "").strip(),
            })
        if not clean:
            return {"error": "Quiz model returned no valid questions.", "raw": raw[:500]}
        return {"questions": clean}
    except Exception as e:
        return {"error": f"Failed to parse quiz response: {e}", "raw": resp.text[:500]}
