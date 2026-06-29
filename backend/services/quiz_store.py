"""Lightweight JSON-file based store for quizzes and their responses.

Schema on disk (data/quizzes/<id>.json):
{
    "id": "abc123",
    "title": "Slide 3 Quiz",
    "page": 3,
    "created_at": "2026-04-29T12:00:00",
    "questions": [ {question, options{A,B,C,D}, answer, explanation}, ... ],
    "responses": [
        {
            "name": "Alice",
            "submitted_at": "2026-04-29T12:05:00",
            "answers": {"q1": "A", "q2": "C", ...},
            "score": 4,
            "total": 5
        }
    ]
}
"""
import json
import os
import re
import secrets
import threading
from datetime import datetime
from typing import Optional

_LOCK = threading.Lock()
_DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "quizzes",
)
os.makedirs(_DATA_DIR, exist_ok=True)

_QUIZ_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def _path(quiz_id: str) -> str:
    if not isinstance(quiz_id, str) or not _QUIZ_ID_RE.fullmatch(quiz_id):
        raise ValueError("invalid quiz id")

    base_dir = os.path.realpath(_DATA_DIR)
    candidate = os.path.realpath(os.path.join(base_dir, f"{quiz_id}.json"))
    if os.path.commonpath([base_dir, candidate]) != base_dir:
        raise ValueError("invalid quiz path")
    return candidate


def create_quiz(title: str, page, questions: list) -> str:
    """Persist a new quiz; return its public id."""
    quiz_id = secrets.token_urlsafe(8)
    record = {
        "id": quiz_id,
        "title": title,
        "page": page,
        "created_at": datetime.utcnow().isoformat(timespec="seconds"),
        "questions": questions,
        "responses": [],
    }
    with _LOCK, open(_path(quiz_id), "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2, ensure_ascii=False)
    return quiz_id


def get_quiz(quiz_id: str) -> Optional[dict]:
    try:
        p = _path(quiz_id)
    except ValueError:
        return None
    if not os.path.exists(p):
        return None
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def add_response(quiz_id: str, name: str, answers: dict) -> Optional[dict]:
    """Score and persist a user's response. Returns the saved response dict (with score) or None if quiz missing."""
    try:
        p = _path(quiz_id)
    except ValueError:
        return None
    with _LOCK:
        if not os.path.exists(p):
            return None
        with open(p, "r", encoding="utf-8") as f:
            record = json.load(f)

        total = len(record["questions"])
        score = 0
        per_question = []
        for idx, q in enumerate(record["questions"], start=1):
            key = f"q{idx}"
            given = answers.get(key)
            correct = q.get("answer")
            is_correct = given == correct
            if is_correct:
                score += 1
            per_question.append({
                "question": q["question"],
                "given": given,
                "correct": correct,
                "is_correct": is_correct,
                "explanation": q.get("explanation", ""),
                "options": q.get("options", {}),
            })

        response = {
            "name": (name or "Anonymous").strip()[:80],
            "submitted_at": datetime.utcnow().isoformat(timespec="seconds"),
            "answers": answers,
            "score": score,
            "total": total,
        }
        record["responses"].append(response)

        with open(p, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, ensure_ascii=False)

    response["per_question"] = per_question
    return response


def quiz_metrics(quiz_id: str) -> Optional[dict]:
    try:
        p = _path(quiz_id)
    except ValueError:
        return None
    """Aggregate stats for the owner dashboard."""
    record = get_quiz(quiz_id)
    if not record:
        return None
    questions = record["questions"]
    responses = record["responses"]
    total_attempts = len(responses)
    avg_score = (
        round(sum(r["score"] for r in responses) / total_attempts, 2)
        if total_attempts else 0
    )
    max_score = len(questions)
    avg_pct = round((avg_score / max_score) * 100, 1) if max_score else 0

    per_question = []
    for idx, q in enumerate(questions, start=1):
        key = f"q{idx}"
        correct_count = 0
        option_counts = {"A": 0, "B": 0, "C": 0, "D": 0, "_blank": 0}
        for r in responses:
            given = r["answers"].get(key)
            if given in option_counts:
                option_counts[given] += 1
            else:
                option_counts["_blank"] += 1
            if given == q["answer"]:
                correct_count += 1
        per_question.append({
            "index": idx,
            "question": q["question"],
            "answer": q["answer"],
            "options": q["options"],
            "explanation": q.get("explanation", ""),
            "correct_count": correct_count,
            "correct_pct": round((correct_count / total_attempts) * 100, 1) if total_attempts else 0,
            "option_counts": option_counts,
        })

    return {
        "id": record["id"],
        "title": record["title"],
        "page": record.get("page"),
        "created_at": record["created_at"],
        "total_attempts": total_attempts,
        "avg_score": avg_score,
        "max_score": max_score,
        "avg_pct": avg_pct,
        "per_question": per_question,
        "responses": responses,
    }
