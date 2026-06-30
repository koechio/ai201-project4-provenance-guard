import os
import uuid

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

load_dotenv()

from core.database import get_log, get_submission, init_db, insert_submission, update_appeal
from core.detection import classify

app = Flask(__name__)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)

with app.app_context():
    init_db()


@app.errorhandler(429)
def rate_limit_handler(e):
    return jsonify({"error": "Rate limit exceeded. Please wait before submitting again."}), 429


@app.errorhandler(404)
def not_found_handler(e):
    return jsonify({"error": "Content not found"}), 404


@app.route("/submit", methods=["POST"])
@limiter.limit("10 per minute;100 per day")
def submit():
    data = request.get_json(silent=True) or {}

    text = data.get("text", "").strip()
    creator_id = data.get("creator_id", "").strip()

    if not text or not creator_id:
        return jsonify({"error": "Both 'text' and 'creator_id' fields are required"}), 400

    if len(text) < 50:
        return jsonify({"error": "Text must be at least 50 characters"}), 400

    result = classify(text)
    content_id = str(uuid.uuid4())

    insert_submission(
        content_id=content_id,
        creator_id=creator_id,
        text=text,
        llm_score=result["llm_score"],
        heur_score=result["heur_score"],
        final_score=result["final_score"],
        attribution=result["attribution"],
        label=result["label"],
    )

    return jsonify({
        "content_id": content_id,
        "attribution": result["attribution"],
        "confidence": result["final_score"],
        "label": result["label"],
        "status": "classified",
    }), 200


@app.route("/appeal", methods=["POST"])
def appeal():
    data = request.get_json(silent=True) or {}

    content_id = data.get("content_id", "").strip()
    creator_reasoning = data.get("creator_reasoning", "").strip()

    if not content_id or not creator_reasoning:
        return jsonify({"error": "Both 'content_id' and 'creator_reasoning' fields are required"}), 400

    submission = get_submission(content_id)
    if not submission:
        return jsonify({"error": "Content not found"}), 404

    update_appeal(content_id, creator_reasoning)

    return jsonify({
        "content_id": content_id,
        "status": "under_review",
        "message": "Your appeal has been received and is under review.",
    }), 200


@app.route("/log", methods=["GET"])
def log():
    try:
        limit = min(int(request.args.get("limit", 20)), 100)
    except (ValueError, TypeError):
        limit = 20

    entries = get_log(limit)

    formatted = [
        {
            "content_id": e["content_id"],
            "creator_id": e["creator_id"],
            "timestamp": e["created_at"],
            "attribution": e["attribution"],
            "confidence": e["final_score"],
            "llm_score": e["llm_score"],
            "heur_score": e["heur_score"],
            "status": e["status"],
            "appeal_reasoning": e["creator_reasoning"],
        }
        for e in entries
    ]

    return jsonify({"entries": formatted}), 200


if __name__ == "__main__":
    app.run(debug=True)
