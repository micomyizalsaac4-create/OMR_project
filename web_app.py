"""Web dashboard for viewing NESA OMR results."""

import os
from pathlib import Path

import mysql.connector
from flask import Flask, jsonify, redirect, render_template, request, session, url_for


app = Flask(__name__)
BASE_DIR = Path(__file__).parent
session_secret = os.environ.get("NESA_SESSION_SECRET")
if not session_secret:
    raise RuntimeError("Set NESA_SESSION_SECRET before starting the results dashboard.")
app.secret_key = session_secret


def database_connection():
    password = os.environ.get("MYSQL_PASSWORD")
    if password is None:
        raise RuntimeError("Set MYSQL_PASSWORD before starting the results dashboard.")
    return mysql.connector.connect(
        host=os.environ.get("MYSQL_HOST", "127.0.0.1"),
        port=int(os.environ.get("MYSQL_PORT", "3306")),
        user=os.environ.get("MYSQL_USER", "root"),
        password=password,
        database=os.environ.get("MYSQL_DATABASE", "nesa_db"),
    )


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/check-results")
def check_results():
    return render_template("index.html", active_page="check-results")


@app.get("/help")
def help_page():
    return render_template("help.html")
    
@app.get("/technology")
def technology_page():
    return render_template("technology.html")


@app.get("/admin")
def admin():
    if not session.get("admin_authenticated"):
        return redirect(url_for("admin_login"))
    return render_template("admin.html")


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    error = None
    if request.method == "POST":
        if (
            request.form.get("username") == os.environ.get("NESA_ADMIN_USER", "admin")
            and request.form.get("password") == os.environ.get("NESA_ADMIN_PASSWORD")
        ):
            session["admin_authenticated"] = True
            return redirect(url_for("admin"))
        error = "Invalid administrator credentials."
    return render_template("admin_login.html", error=error)


@app.post("/admin/logout")
def admin_logout():
    session.pop("admin_authenticated", None)
    return redirect(url_for("index"))


@app.get("/api/results")
def results():
    candidate_id = request.args.get("candidate_id", "").strip()
    exam_id = request.args.get("exam_id", "").strip()
    is_admin = session.get("admin_authenticated", False)
    if not candidate_id and not is_admin:
        return jsonify({"error": "Enter a candidate ID to view a result."}), 400
    query = (
        "SELECT candidate_id, exam_id, answers, score, scan_time "
        "FROM omr WHERE 1=1"
    )
    values: list[int] = []
    if candidate_id:
        if not candidate_id.isdigit():
            return jsonify({"error": "Candidate ID must be numeric."}), 400
        query += " AND candidate_id = %s"
        values.append(int(candidate_id))
    if exam_id:
        if not exam_id.isdigit():
            return jsonify({"error": "Exam ID must be numeric."}), 400
        query += " AND exam_id = %s"
        values.append(int(exam_id))
    query += " ORDER BY scan_time DESC"

    connection = None
    cursor = None
    try:
        connection = database_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(query, values)
        records = cursor.fetchall()
        for record in records:
            for key, value in record.items():
                if hasattr(value, "isoformat"):
                    record[key] = value.isoformat()
        return jsonify(records)
    except (mysql.connector.Error, RuntimeError) as error:
        return jsonify({"error": str(error)}), 500
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
    )