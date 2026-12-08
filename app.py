from __future__ import annotations
from flask_cors import CORS 



import json
import threading
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = BASE_DIR / "templates"
DATA_DIR = BASE_DIR / "data"
SCORES_FILE = DATA_DIR / "scores.json"
MUSIC_DIR = TEMPLATE_DIR / "holiday-music"
MEMES_DIR = TEMPLATE_DIR / "memes"
FILE_LOCK = threading.Lock()

app = Flask(__name__, template_folder=str(TEMPLATE_DIR))
CORS(app)

@app.get("/holiday-music/<path:filename>")
def serve_holiday_music(filename: str):
    return send_from_directory(MUSIC_DIR, filename)

@app.get("/memes/<path:filename>")
def serve_meme(filename: str):
    return send_from_directory(MEMES_DIR, filename)    

def holiday_tag(dt: datetime) -> str:
    if dt.month == 12 and dt.day == 24:
        return "Christmas Eve"
    if dt.month == 12 and dt.day == 25:
        return "Christmas Day"
    if dt.month == 12 and dt.day == 26:
        return "Boxing Day"
    return dt.strftime("%b %d")


def load_scores() -> list[dict]:
    if not SCORES_FILE.exists():
        return []
    try:
        data = json.loads(SCORES_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_scores_atomic(entries: list[dict]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp_file = SCORES_FILE.with_suffix(".json.tmp")
    tmp_file.write_text(json.dumps(entries, indent=2), encoding="utf-8")
    tmp_file.replace(SCORES_FILE)


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/scores")
def get_scores():
    with FILE_LOCK:
        entries = load_scores()
    sorted_entries = sorted(
        entries,
        key=lambda item: (item.get("score", 0), item.get("wins", 0)),
        reverse=True,
    )
    return jsonify({"scores": sorted_entries[:50]})


@app.post("/api/scores")
def add_score():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Expected a JSON object"}), 400

    raw_name = str(payload.get("name", "")).strip()
    name = raw_name[:24] if raw_name else "Festive Guest"

    difficulty = str(payload.get("difficulty", "Easy")).strip()
    if difficulty not in ("Easy", "Medium", "Hard"):
        difficulty = "Easy"

    try:
        score = int(payload.get("score", 0))
        wins = int(payload.get("wins", 0))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid score or wins value"}), 400

    score = max(0, min(score, 100000))
    wins = max(0, min(wins, 10000))

    now = datetime.now()
    # Keep the in-game day selected by the player; fall back to the server's day.
    day = str(payload.get("day", "")).strip()[:32] or holiday_tag(now)
    record = {
        "name": name,
        "score": score,
        "wins": wins,
        "difficulty": difficulty,
        "day": day,
        "playedAt": str(payload.get("playedAt", "")).strip()[:64]
                  or f"{day} • {now.strftime('%I:%M %p').lstrip('0')}",
        "played_at": now.isoformat(timespec="seconds"),
    }

    # Match the browser's local leaderboard behavior: one best entry per
    # player, difficulty, and selected holiday day instead of duplicate rows.
    with FILE_LOCK:
        entries = load_scores()
        existing_idx = next(
            (i for i, item in enumerate(entries)
             if str(item.get("name", "")).casefold() == name.casefold()
             and item.get("difficulty") == difficulty
             and item.get("day") == day),
            None,
        )
        if existing_idx is not None:
            old = entries[existing_idx]
            record["score"] = max(score, int(old.get("score", 0) or 0))
            record["wins"] = max(wins, int(old.get("wins", 0) or 0))
            entries[existing_idx] = record
        else:
            entries.append(record)
        save_scores_atomic(entries)

    return jsonify({"status": "saved", "entry": record}), 201


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)