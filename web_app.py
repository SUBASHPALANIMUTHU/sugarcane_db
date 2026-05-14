# ======================================
#   Sugarcane Transcriptome Web App
#   Final Clean Version (Subash)
# ======================================

import os
import math

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    make_response,
    abort,
    flash,
    session,
)
import psycopg

LOGIN_USERNAME = "sugarcane_db"
LOGIN_PASSWORD = "ICAR@SBI"
ADMIN_TOKEN = "admin123"
# -------------------------------
#  Flask app & configuration
# -------------------------------
app = Flask(__name__)
app.secret_key = "SBI1912"

# IMPORTANT: %23 = '#' in URL encoding
BLAST_ENABLED = True  # set False when deploying without BLAST
BLAST_BIN = "blastn"

DB_URL = "postgresql://sugarcane_user:password123@localhost:5432/sugarcane_db"

RESULTS_PER_PAGE = 20

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BLAST_DB = os.path.join(BASE_DIR, "sugarcane_transcripts")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Simple admin token for upload page (only you should know this ADMIN_TOKEN = "subash_admin_only_change_this"

# Global author details for footer
AUTHOR_INFO = {
    "creator_name": "Subash Palanimuthu",
    "creator_role": "",
    "supervisor_name": "Dr. Prathima P.T",
    "supervisor_role": "",
    "institute": "Crop Improvement Division<br>ICAR–Sugarcane Breeding Institute, Coimbatore",
}


# -------------------------------
#  Context processor
# ------------------------------
@app.context_processor
def inject_globals():
    """
    Make author info and static photos available to all templates.
    Footer will only show when show_footer=True is passed explicitly.
    """
    creator_photo = url_for("static", filename="img/creator.jpg")
    supervisor_photo = url_for("static", filename="img/supervisor.jpg")

    return dict(
        author=AUTHOR_INFO,
        creator_photo=creator_photo,
        supervisor_photo=supervisor_photo,
    )

# -------------------------------
#  Da4 spacesase helpers
# -------------------------------
def get_db():
    return psycopg.connect(DB_URL)

def increment_stat(key):
    with get_db() as conn, conn.cursor() as cur:
        cur.execute("""
            INSERT INTO usage_stats (key, count)
            VALUES (%s, 1)
            ON CONFLICT (key)
            DO UPDATE SET count = usage_stats.count + 1;
        """, (key,))
        conn.commit()


def get_cultivars():
    """Return sorted list of distinct cultivars."""
    with get_db() as conn, conn.cursor() as cur:
        cur.execute("SELECT DISTINCT cultivar FROM transcripts ORDER BY cultivar;")
        return [row[0] for row in cur.fetchall()]

def get_usage_stats():
    with get_db() as conn, conn.cursor() as cur:
        cur.execute("SELECT key, count FROM usage_stats;")
        return dict(cur.fetchall())

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        if username == LOGIN_USERNAME and password == LOGIN_PASSWORD:
            session["logged_in"] = True
            return redirect(url_for("home"))
        else:
            flash("Invalid username or password", "danger")

    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# -------------------------------
#  HOME PAGE  (Dashboard)
# -------------------------------
@app.route("/")
def home():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    increment_stat("site_visits")

    with get_db() as conn, conn.cursor() as cur:
        # Total transcripts
        cur.execute("SELECT COUNT(*) FROM transcripts;")
        total_transcripts = cur.fetchone()[0] or 0

        # Average length
        cur.execute("SELECT AVG(length) FROM transcripts;")
        avg_length = cur.fetchone()[0] or 0

        # Average GC content
        cur.execute("SELECT AVG(gc_content) FROM transcripts;")
        avg_gc = cur.fetchone()[0] or 0

        # Length range
        cur.execute("SELECT MIN(length), MAX(length) FROM transcripts;")
        min_len, max_len = cur.fetchone()

        # Per-cultivar stats
        cur.execute("""
            SELECT cultivar, COUNT(*), AVG(gc_content)
            FROM transcripts
            GROUP BY cultivar
            ORDER BY cultivar;
        """)
        cultivar_stats = cur.fetchall()

    # ✅ CHART DATA — MUST COME BEFORE stats dict
    chart_labels = [row[0] for row in cultivar_stats]
    chart_counts = [row[1] for row in cultivar_stats]
    chart_avg_gc = [float(row[2]) if row[2] else 0 for row in cultivar_stats]

    stats = {
        "total_transcripts": total_transcripts,
        "avg_length": avg_length,
        "avg_gc": avg_gc,
        "min_length": min_len,
        "max_length": max_len,
        "cultivar_stats": cultivar_stats,
        "chart": {
            "labels": chart_labels,
            "counts": chart_counts,
            "avg_gc": chart_avg_gc,
        },
    }

    # Usage stats (if added)
    try:
        stats_usage = get_usage_stats()
    except:
        stats_usage = {}

    return render_template(
        "home.html",
        stats=stats,
        usage=stats_usage,
        show_footer=True
    )
# -------------------------------
#  SEARCH PAGE
#  - ID / description search
#  - Filters (cultivar, GC, length)
#  - Pagination
#  - Multi-FASTA download

@app.route("/search", methods=["GET", "POST"])
def search():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    # -------------------------------
    # Read filters
    # -------------------------------
    query_text = request.values.get("query", "").strip()
    cultivar = request.values.get("cultivar", "")
    min_gc = request.values.get("min_gc", "")
    max_gc = request.values.get("max_gc", "")
    min_len = request.values.get("min_len", "")
    max_len = request.values.get("max_len", "")

    filters_applied = any([
        query_text,
        cultivar,
        min_gc,
        max_gc,
        min_len,
        max_len
    ])
    # Track search usage
    if query_text or cultivar or min_gc or max_gc or min_len or max_len:
        increment_stat("search_queries")

    # -------------------------------
    # Pagination
    # -------------------------------
    try:
        page = int(request.values.get("page", 1))
    except ValueError:
        page = 1

    if page < 1:
        page = 1

    # -------------------------------
    # Base SQL
    # -------------------------------
    sql = """
        SELECT id, header, cultivar, length, gc_content
        FROM transcripts
        WHERE 1=1
    """
    params = []

    # ID / Header / Description
    if query_text:
        sql += " AND (header ILIKE %s OR description ILIKE %s)"
        like_pattern = f"%{query_text}%"
        params.extend([like_pattern, like_pattern])

    # Cultivar filter
    if cultivar:
        sql += " AND cultivar = %s"
        params.append(cultivar)

    # GC filters
    if min_gc:
        sql += " AND gc_content >= %s"
        params.append(min_gc)

    if max_gc:
        sql += " AND gc_content <= %s"
        params.append(max_gc)

    # Length filters
    if min_len:
        sql += " AND length >= %s"
        params.append(min_len)

    if max_len:
        sql += " AND length <= %s"
        params.append(max_len)

    # -------------------------------
    # Execute queries
    # -------------------------------
    with get_db() as conn, conn.cursor() as cur:

        # Count results
        count_sql = "SELECT COUNT(*) FROM (" + sql + ") AS sub"
        cur.execute(count_sql, params)
        total_results = cur.fetchone()[0] or 0

        total_pages = max(1, math.ceil(total_results / RESULTS_PER_PAGE))

        if page > total_pages:
            page = total_pages

        # Pagination window
        page_start = max(1, page - 2)
        page_end = min(total_pages, page + 2)

        offset = (page - 1) * RESULTS_PER_PAGE

        final_sql = sql + " ORDER BY id LIMIT %s OFFSET %s"
        final_params = params + [RESULTS_PER_PAGE, offset]

        cur.execute(final_sql, final_params)
        results = cur.fetchall()

    cultivars = get_cultivars()

    # ----------------------------
    # CHART DATA (CORRECT & SAFE)
    # ----------------------------
    chart_data = None
    chart_title = None

    # Decide bin size
    if not filters_applied:
        bin_size = 1000
        chart_title = "Overall Transcript Length Distribution"
    else:
        bin_size = 250
        chart_title = "Transcript Length Distribution (Filtered)"

    # Base chart SQL
    chart_sql = f"""
        SELECT
          cultivar,
          FLOOR(length / {bin_size}) * {bin_size} AS bin_start,
          COUNT(*) AS cnt
        FROM transcripts
        WHERE 1=1
    """
    chart_params = []

    # SAME filters as search
    if query_text:
        chart_sql += " AND (header ILIKE %s OR description ILIKE %s)"
        chart_params.extend([f"%{query_text}%", f"%{query_text}%"])

    if cultivar:
        chart_sql += " AND cultivar = %s"
        chart_params.append(cultivar)

    if min_len:
        chart_sql += " AND length >= %s"
        chart_params.append(min_len)

    if max_len:
        chart_sql += " AND length <= %s"
        chart_params.append(max_len)

    # Add GROUP BY LAST
    chart_sql += """
        GROUP BY cultivar, bin_start
        ORDER BY cultivar, bin_start
    """

    with get_db() as conn, conn.cursor() as cur:
        cur.execute(chart_sql, chart_params)
        rows = cur.fetchall()

    # Build chart structure
    labels_set = set()
    data = {}

    for cv, bin_start, cnt in rows:
        label = f"{int(bin_start)}–{int(bin_start + bin_size)}"
        labels_set.add(label)
        data.setdefault(cv, {})[label] = cnt

    labels = sorted(labels_set, key=lambda x: int(x.split("–")[0]))

    chart_data = {
        "mode": "binned",
        "labels": labels,
        "data": data
    }

    # ----------------------------
    # FINAL RETURN (ONLY ONE)
    # ----------------------------
    return render_template(
        "search.html",
        results=results,
        chart_data=chart_data,
        chart_title=chart_title,
        query=query_text,
        cultivar=cultivar,
        min_gc=min_gc,
        max_gc=max_gc,
        min_len=min_len,
        max_len=max_len,
        total_results=total_results,
        total_pages=total_pages,
        page=page,
        page_start=page_start,
        page_end=page_end,
        cultivars=cultivars,
        show_footer=False
    )

# -------------------------------
#  DOWNLOAD ALL FILTERED RESULTS
# -------------------------------
@app.route("/download_filtered")
def download_filtered():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    query_text = request.args.get("query", "").strip()
    cultivar = request.args.get("cultivar", "")
    min_gc = request.args.get("min_gc", "")
    max_gc = request.args.get("max_gc", "")
    min_len = request.args.get("min_len", "")
    max_len = request.args.get("max_len", "")

    sql = """
        SELECT header, sequence
        FROM transcripts
        WHERE 1=1
    """
    params = []

    if query_text:
        sql += " AND (header ILIKE %s OR description ILIKE %s)"
        like = f"%{query_text}%"
        params.extend([like, like])

    if cultivar:
        sql += " AND cultivar = %s"
        params.append(cultivar)

    if min_gc:
        sql += " AND gc_content >= %s"
        params.append(min_gc)

    if max_gc:
        sql += " AND gc_content <= %s"
        params.append(max_gc)

    if min_len:
        sql += " AND length >= %s"
        params.append(min_len)

    if max_len:
        sql += " AND length <= %s"
        params.append(max_len)

    with get_db() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()

    if not rows:
        abort(404)


    # ✅ COUNT FILTERED DOWNLOAD
    increment_stat("filtered_downloads")

    fasta_lines = []
    for header, sequence in rows:
        fasta_lines.append(f">{header}")
        fasta_lines.append(sequence)

    resp = make_response("\n".join(fasta_lines) + "\n")
    resp.headers["Content-Type"] = "text/plain"
    resp.headers["Content-Disposition"] = "attachment; filename=filtered_transcripts.fasta"
    return resp


# -------------------------------
#  MULTI-FASTA DOWNLOAD
# -------------------------------
@app.route("/download_selected", methods=["POST"])
def download_selected():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
     # ids[] from checkboxes in search 4 spacesle
    id_list = request.form.getlist("ids")
    if not id_list:
        flash("No transcripts selected for download.", "warning")
        return redirect(url_for("search"))

    # Convert to integers safely
    try:
        ids = [int(x) for x in id_list]
    except ValueError:
        flash("Invalid transcript IDs.", "danger")
        return redirect(url_for("search"))

    with get_db() as conn, conn.cursor() as cur:
        # Preserve input FASTA structure: header + sequence only
        cur.execute(
            """
            SELECT header, sequence
            FROM transcripts
            WHERE id = ANY(%s)
            ORDER BY id;
            """,
            (ids,),
        )
        rows = cur.fetchall()

    if not rows:
        flash("No valid transcripts found for the selected IDs.", "warning")
        return redirect(url_for("search"))

    increment_stat("fasta_downloads")

    # Multi-FASTA content
    lines = []
    for header, sequence in rows:
        lines.append(f">{header}")
        lines.append(sequence)

    fasta_text = "\n".join(lines) + "\n"

    resp = make_response(fasta_text)
    resp.headers["Content-Type"] = "text/plain; charset=utf-8"
    resp.headers["Content-Disposition"] = "attachment; filename=selected_transcripts.fasta"
    return resp


# -------------------------------
#  SINGLE TRANSCRIPT VIEW
#  (two side-by-side cards)
# -------------------------------
@app.route("/transcript/<int:tid>")
def transcript_view(tid: int):
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    with get_db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, header, cultivar, length, gc_content, sequence, description
            FROM transcripts
            WHERE id = %s;
            """,
            (tid,),
        )
        row = cur.fetchone()

    if not row:
        abort(404)

    t = {
        "id": row[0],
        "header": row[1],
        "cultivar": row[2],
        "length": row[3],
        "gc_content": row[4],
        "sequence": row[5],
        "description": row[6],
    }

    return render_template("transcript.html", t=t, show_footer=False)


# -------------------------------
#  SINGLE FASTA DOWNLOAD
# -------------------------------
@app.route("/download/<int:tid>.fasta")
def download_fasta(tid):
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    with get_db() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT header, sequence FROM transcripts WHERE id = %s;",
            (tid,)
        )
        row = cur.fetchone()

    if not row:
        abort(404)

    # ✅ ONE unified FASTA counter
    increment_stat("fasta_downloads")

    header, sequence = row
    safe_name = header.split()[0].replace(" ", "_").replace("/", "_")
    fasta = f">{header}\n{sequence}\n"

    resp = make_response(fasta)
    resp.headers["Content-Type"] = "text/plain; charset=utf-8"
    resp.headers["Content-Disposition"] = f"attachment; filename={safe_name}.fasta"
    return resp

# -------------------------------
#  ABOUT PAGE
# -------------------------------
@app.route("/about")
def about():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    cultivar_list = get_cultivars()
    return render_template("about.html", cultivars=cultivar_list, show_footer=False)


# -------------------------------
#  ADMIN: Upload author image
#  (kept if you want later)
# -------------------------------
@app.route("/admin/upload-author", methods=["GET", "POST"])
def upload_author():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if request.method == "POST":
        token = request.form.get("token", "").strip()
        if token != ADMIN_TOKEN:
            flash("Invalid admin token. Access denied.", "danger")
            return redirect(url_for("upload_author"))

        file = request.files.get("author_image")
        if not file or file.filename == "":
            flash("No file selected.", "warning")
            return redirect(url_for("upload_author"))

        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in [".png", ".jpg", ".jpeg", ".gif"]:
            flash("Please upload a PNG/JPG/GIF image.", "warning")
            return redirect(url_for("upload_author"))

        save_name = "team" + ext
        save_path = os.path.join(UPLOAD_FOLDER, save_name)

        # Remove old images
        for fname in os.listdir(UPLOAD_FOLDER):
            if fname.lower().endswith((".png", ".jpg", ".jpeg", ".gif")):
                os.remove(os.path.join(UPLOAD_FOLDER, fname))

        file.save(save_path)
        flash("Author image updated successfully!", "success")
        return redirect(url_for("home"))

    return render_template("upload.html", show_footer=False)

@app.route("/blast", methods=["GET", "POST"])
def blast():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if not BLAST_ENABLED:
        return render_template("blast.html", disabled=True)

    results = None
    query_seq = ""

    if request.method == "POST":
        increment_stat("blast_runs")

        query_seq = request.form.get("sequence", "").strip()

        if not query_seq:
            flash("Please paste a nucleotide sequence.", "warning")
            return redirect(url_for("blast"))

        query_fasta = os.path.join(BASE_DIR, "tmp_query.fasta")
        with open(query_fasta, "w") as f:
            if not query_seq.startswith(">"):
                f.write(">query\n")
            f.write(query_seq + "\n")

        out_file = os.path.join(BASE_DIR, "tmp_blast.out")

        cmd = (
            f"{BLAST_BIN} "
            f"-query {query_fasta} "
            f"-db {BLAST_DB} "
            f"-outfmt '6 sseqid pident length evalue bitscore' "
            f"-max_target_seqs 20 "
            f"> {out_file}"
        )

        os.system(cmd)

        results = []
        with open(out_file) as f:
            for line in f:
                sid, pid, length, evalue, bitscore = line.strip().split()
                results.append({
                    "id": sid,
                    "pident": float(pid),
                    "length": int(length),
                    "evalue": evalue,
                    "bitscore": float(bitscore),
                })

        results.sort(key=lambda x: x["pident"], reverse=True)

    return render_template(
        "blast.html",
        results=results,
        sequence=query_seq,
        disabled=False,
        show_footer=False,
    )


@app.route("/blast_hit/<path:header>")
def blast_hit(header):
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    with get_db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id
            FROM transcripts
            WHERE header LIKE %s
            ORDER BY id
            LIMIT 1;
            """,
            (header + "%",)
        )
        row = cur.fetchone()

    if not row:
        abort(404)

    return redirect(url_for("transcript_view", tid=row[0]))


# -------------------------------
#  Run app
# -------------------------------
if __name__ == "__main__":
    # host="0.0.0.0" so you can view from browser on Windows
    app.run(host="0.0.0.0", port=5000, debug=True)
