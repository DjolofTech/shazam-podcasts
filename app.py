"""Page: record from the microphone (or upload a clip), get the episode, the start time and the links.

  python app.py          ->  http://localhost:5000
"""
import tempfile
from pathlib import Path

from flask import Flask, jsonify, render_template, request

from shazam import db
from shazam.matcher import match_file

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024   # 100 MB


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/match")
def api_match():
    f = request.files.get("clip")
    if not f or not f.filename:
        return jsonify(error="No file uploaded"), 400
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / ("clip" + Path(f.filename).suffix[:8])
        f.save(path)
        try:
            quick = request.form.get("quick") == "1"   # early try while still recording: no speed retries
            with db.connect() as conn:
                result = match_file(conn, path, try_tempos=not quick)
        except Exception as e:   # ffmpeg could not decode, DB down...
            return jsonify(error=str(e)[:300]), 500
    return jsonify(result)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
