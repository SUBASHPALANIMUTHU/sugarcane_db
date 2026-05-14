#!/usr/bin/env python3

import argparse
from pathlib import Path
from Bio import SeqIO
import psycopg


def insert_batch(cur, batch):
    """
    Insert a batch of rows into PostgreSQL.
    We do NOT insert length because it's a generated column.
    """
    sql = """
        INSERT INTO transcripts (header, sequence, cultivar, description)
        VALUES (%s, %s, %s, %s)
    """
    cur.executemany(sql, batch)


def ingest_fasta(db_url, fasta_path, cultivar):
    fasta_path = Path(fasta_path)

    print(f"\n📥 Processing: {fasta_path} | Cultivar: {cultivar}")

    # connect
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:

            batch = []
            batch_size = 500

            for record in SeqIO.parse(str(fasta_path), "fasta"):
                header = record.id
                seq = str(record.seq)
                desc = record.description.replace(record.id, "").strip()

                batch.append((header, seq, cultivar, desc))

                if len(batch) >= batch_size:
                    insert_batch(cur, batch)
                    conn.commit()
                    batch = []

            if batch:
                insert_batch(cur, batch)
                conn.commit()

    print("✅ DONE\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-url", required=True)
    parser.add_argument("--fasta", required=True)
    parser.add_argument("--cultivar", required=True)

    args = parser.parse_args()

    ingest_fasta(args.db_url, args.fasta, args.cultivar)
