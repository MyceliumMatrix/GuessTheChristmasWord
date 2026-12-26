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


import random
import string
import time

ROOMS: dict[str, dict] = {}
ROOM_TTL_SECONDS = 60 * 60 * 12
ROOMS_LOCK = threading.Lock()


def _make_code() -> str:
    while True:
        code = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
        if code not in ROOMS:
            return code


def _prune_rooms() -> None:
    now = time.time()
    stale = [k for k, v in ROOMS.items() if now - v["updated_at"] > ROOM_TTL_SECONDS]
    for k in stale:
        del ROOMS[k]


@app.post("/api/rooms")
def create_room():
    data = request.get_json(silent=True) or {}
    word = str(data.get("word") or "").strip().upper()
    hint = str(data.get("hint") or "").strip()
    if not word or not word.isalpha():
        return jsonify({"error": "Invalid word"}), 400

    host_name = str(data.get("name") or "Player 1").strip()[:24] or "Player 1"
    max_misses = max(3, min(10, int(data.get("maxMisses", 6) or 6)))

    with ROOMS_LOCK:
        _prune_rooms()
        code = _make_code()
        room = {
            "code": code,
            "version": 1,
            "updated_at": time.time(),
            "day": str(data.get("day") or "Christmas Day")[:32],
            "difficulty": str(data.get("difficulty") or "Easy")[:16],
            "word": word,
            "hint": hint or "Festive clue",
            "maxMisses": max_misses,
            "misses": 0,
            "guessed": [],
            "roundState": "playing",
            "currentTurnIdx": 0,
            "lastAction": f"{host_name} opened the room.",
            "players": [
                {"name": host_name, "score": 0, "wins": 0, "streak": 0}
            ],
        }
        ROOMS[code] = room

    return jsonify({"code": code, "seat": 0, "room": room}), 201


@app.post("/api/rooms/<code>/join")
def join_room(code: str):
    clean = (code or "").strip().upper()
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "Player 2").strip()[:24] or "Player 2"
    requested_seat = data.get("seat")

    with ROOMS_LOCK:
        _prune_rooms()
        room = ROOMS.get(clean)
        if not room:
            return jsonify({"error": "Room not found or expired"}), 404

        if isinstance(requested_seat, int) and 0 <= requested_seat < len(room["players"]):
            seat = requested_seat
            room["players"][seat]["name"] = name
            room["version"] += 1
        elif len(room["players"]) < 2:
            room["players"].append({"name": name, "score": 0, "wins": 0, "streak": 0})
            seat = len(room["players"]) - 1
            room["lastAction"] = f"{name} joined the sleigh!"
            room["version"] += 1
        else:
            seat = 1
            room["players"][seat]["name"] = name
            room["version"] += 1

        room["updated_at"] = time.time()

    return jsonify({"code": room["code"], "seat": seat, "room": room})


@app.get("/api/rooms/<code>")
def get_room(code: str):
    clean = (code or "").strip().upper()
    with ROOMS_LOCK:
        room = ROOMS.get(clean)
        if not room:
            return jsonify({"error": "Room not found"}), 404
        return jsonify({"room": room})


@app.post("/api/rooms/<code>/guess")
def room_guess(code: str):
    clean = (code or "").strip().upper()
    data = request.get_json(silent=True) or {}
    letter = str(data.get("letter") or "").strip().upper()
    expected_version = data.get("version")

    try:
        seat = int(data.get("seat", -1))
    except (TypeError, ValueError):
        seat = -1

    with ROOMS_LOCK:
        room = ROOMS.get(clean)
        if not room:
            return jsonify({"error": "Room not found"}), 404

        if room["roundState"] != "playing":
            return jsonify({"error": "Round already finished", "room": room}), 409
        if seat < 0 or seat >= len(room["players"]) or seat != room["currentTurnIdx"]:
            return jsonify({"error": "Not your turn", "room": room}), 409
        if expected_version is not None and expected_version != room["version"]:
            return jsonify({"error": "Stale state", "room": room}), 409
        if len(letter) != 1 or not letter.isalpha():
            return jsonify({"error": "Invalid letter", "room": room}), 400

        if letter in room["guessed"]:
            return jsonify({"room": room})

        room["guessed"].append(letter)
        active = room["players"][seat]

        if letter in room["word"]:
            occurrences = room["word"].count(letter)
            active["score"] += occurrences * 3
            if all(ch in room["guessed"] for ch in room["word"]):
                bonus = 10 + max(0, (room["maxMisses"] - room["misses"])) * 2
                active["score"] += bonus
                active["wins"] += 1
                active["streak"] = active.get("streak", 0) + 1
                room["roundState"] = "won"
                room["lastAction"] = f"{active['name']} solved \"{room['word']}\" (+{occurrences * 3 + bonus} pts)!"
            else:
                room["lastAction"] = f"{active['name']} hit \"{letter}\" (+{occurrences * 3} pts) — keeps turn!"
        else:
            room["misses"] += 1
            if room["misses"] >= room["maxMisses"]:
                active["streak"] = 0
                room["roundState"] = "lost"
                room["lastAction"] = f"Out of chances! The word was \"{room['word']}\"."
            else:
                room["currentTurnIdx"] = (seat + 1) % len(room["players"])
                next_name = room["players"][room["currentTurnIdx"]]["name"]
                room["lastAction"] = f"{active['name']} missed \"{letter}\" — {next_name}'s turn!"

        room["version"] += 1
        room["updated_at"] = time.time()
        return jsonify({"room": room})


@app.post("/api/rooms/<code>/next")
def room_next_word(code: str):
    clean = (code or "").strip().upper()
    data = request.get_json(silent=True) or {}
    word = str(data.get("word") or "").strip().upper()
    hint = str(data.get("hint") or "").strip()
    if not word or not word.isalpha():
        return jsonify({"error": "Invalid word"}), 400

    with ROOMS_LOCK:
        room = ROOMS.get(clean)
        if not room:
            return jsonify({"error": "Room not found"}), 404

        room["word"] = word
        room["hint"] = hint or "Festive clue"
        room["guessed"] = []
        room["misses"] = 0
        room["roundState"] = "playing"
        if room["players"]:
            room["currentTurnIdx"] = (room["currentTurnIdx"] + 1) % len(room["players"])
            room["lastAction"] = f"New round! {room['players'][room['currentTurnIdx']]['name']} goes first."
        room["version"] += 1
        room["updated_at"] = time.time()
        return jsonify({"room": room})


        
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