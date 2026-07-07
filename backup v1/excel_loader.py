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
