"""
excel_loader.py
================================================================
Membaca file Excel "Email dan Nama Petugas" menjadi dict
{email_lowercase: nama} untuk dipakai sebagai pelengkap referensi petugas.
"""

import pandas as pd


def load_email_to_nama(xlsx_path: str, email_col: str = "Email", nama_col: str = "Nama") -> dict[str, str]:
    df = pd.read_excel(xlsx_path, usecols=[email_col, nama_col])
    df[email_col] = df[email_col].astype(str).str.strip().str.lower()
    df[nama_col] = df[nama_col].astype(str).str.strip()
    df = df.dropna(subset=[email_col, nama_col])
    df = df[df[email_col] != ""]
    return dict(zip(df[email_col], df[nama_col]))


def load_assignment_ids(xlsx_path: str, id_col: str = "assignmentId") -> list[str]:
    """
    Membaca file Excel berisi daftar assignmentId (1 kolom) untuk fitur
    'Detail Assignment'. Kolom dicari case-insensitive supaya pengguna tidak
    perlu khawatir soal kapitalisasi header ('AssignmentId', 'Assignment ID', dst).
    """
    df = pd.read_excel(xlsx_path)

    # cari kolom yang namanya cocok (case-insensitive, spasi/underscore diabaikan)
    def _normalize(s: str) -> str:
        return str(s).strip().lower().replace(" ", "").replace("_", "")

    target = _normalize(id_col)
    matched_col = None
    for col in df.columns:
        if _normalize(col) == target:
            matched_col = col
            break

    if matched_col is None:
        # fallback: kalau cuma ada 1 kolom di file, anggap itu kolom assignmentId-nya
        if len(df.columns) == 1:
            matched_col = df.columns[0]
        else:
            raise ValueError(
                f"Kolom '{id_col}' tidak ditemukan di file Excel. "
                f"Kolom yang ada: {list(df.columns)}"
            )

    ids = df[matched_col].astype(str).str.strip()
    ids = ids[(ids != "") & (ids.str.lower() != "nan")]
    return ids.drop_duplicates().tolist()
