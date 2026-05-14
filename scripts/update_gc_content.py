import psycopg
from Bio.SeqUtils import GC

DB_URL = "postgresql://sugarcane_user:Subash480##@localhost/sugarcane_db"

def update_gc():
    with psycopg.connect(DB_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, sequence FROM transcripts;")
            rows = cur.fetchall()

            for _id, seq in rows:
                gc = GC(seq)
                cur.execute(
                    "UPDATE transcripts SET gc_content = %s WHERE id = %s",
                    (gc, _id)
                )
            conn.commit()
    print("GC content updated ✓")

if __name__ == "__main__":
    update_gc()
