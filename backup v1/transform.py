"""
transform.py
================================================================
Mengubah data mentah dari FASIH-SM menjadi struktur baris/tabel
siap simpan ke Google Sheets.
"""

from typing import Optional


# ----------------------------------------------------------------------
# Split kode wilayah hierarkis menjadi komponen per level.
# Format: PP KK KKK DDD SSSS XX
#   2 digit provinsi, 2 digit kabupaten, 3 digit kecamatan,
#   3 digit kelurahan/desa, 4 digit SLS, 2 digit SubSLS  (total 16 digit)
# ----------------------------------------------------------------------
def split_region_code(region_code: str) -> dict:
    code = (region_code or "").strip()
    code = code.ljust(16, "0")  # jaga-jaga jika lebih pendek dari harapan
    return {
        "kode_provinsi": code[0:2],
        "kode_kabupaten": code[0:4],     # kumulatif provinsi+kabupaten, lazim dipakai sbg level2FullCode
        "kode_kecamatan": code[0:7],     # kumulatif s.d. kecamatan, lazim dipakai sbg level3FullCode
        "kode_kelurahan": code[0:10],    # kumulatif s.d. kelurahan, lazim dipakai sbg level4FullCode
        "kode_sls": code[0:14],
        "kode_subsls": code[0:16],
    }


def resolve_region_name(full_code: str, region_lookup: dict) -> str:
    """Cari nama wilayah dari lookup {kode: {name, level}} hasil build_region_lookup()."""
    info = region_lookup.get(full_code)
    return info["name"] if info else ""


def flatten_progress_report(
    progress_items: list[dict],
    region_lookup: dict,
    user_lookup: Optional[dict] = None,
) -> list[dict]:
    """
    Ubah hasil get_progress_by_responsibility() (list per-user dengan
    regionSummary[].statusBreakdown[]) menjadi baris granular:
    1 baris = 1 kombinasi (petugas, wilayah/region_code, status).

    Baris Pengawas dan Pencacah TETAP TERPISAH (tidak digabung/di-join di
    backend) -- supaya tidak ada data yang hilang/terbuang hanya karena
    belum ketemu pasangannya. Penggabungan Pengawas<->Pencacah berdasarkan
    region_code yang sama dilakukan di sisi WEB MONITORING (client-side),
    bukan di tahap extract ini.
    """
    rows = []
    for item in progress_items:
        user_id = item.get("userId", "")
        username = item.get("username", "")
        email = item.get("email", username)
        role_name = item.get("roleName", "")

        nama = ""
        if user_lookup and user_id in user_lookup:
            nama = user_lookup[user_id].get("nama", "")

        for region in (item.get("regionSummary") or []):
            region_code = region.get("regionCode", "")
            region_parts = split_region_code(region_code)
            nama_kecamatan = resolve_region_name(region_parts["kode_kecamatan"], region_lookup)
            nama_kelurahan = resolve_region_name(region_parts["kode_kelurahan"], region_lookup)

            for status_item in (region.get("statusBreakdown") or []):
                rows.append({
                    "user_id": user_id,
                    "email": email,
                    "nama_petugas": nama,
                    "role": role_name,
                    "kode_kecamatan": region_parts["kode_kecamatan"],
                    "nama_kecamatan": nama_kecamatan,
                    "kode_kelurahan": region_parts["kode_kelurahan"],
                    "nama_kelurahan": nama_kelurahan,
                    "region_code": region_code,
                    "status": status_item.get("status", ""),
                    "jumlah": status_item.get("count", 0),
                })
    return rows


# ----------------------------------------------------------------------
# Referensi Petugas: gabungkan allocations-view (userId+email) + Excel (email+nama)
# ----------------------------------------------------------------------

def build_petugas_reference(
    pengawas_allocations: list[dict],
    pencacah_allocations: list[dict],
    email_to_nama: dict[str, str],
) -> list[dict]:
    """
    pengawas_allocations / pencacah_allocations: list hasil get_all_allocations()
      tiap item punya 'userId', 'username'/'email', 'roleName'
    email_to_nama: dict {email_lowercase: nama} dari file Excel referensi

    Return: list of dict siap tulis ke Sheet Referensi_Petugas
            {userId, email, nama, role}
    """
    rows = []
    for role_label, allocations in (("Pengawas", pengawas_allocations), ("Pencacah", pencacah_allocations)):
        for item in allocations:
            email = (item.get("email") or item.get("username") or "").strip().lower()
            nama = email_to_nama.get(email, "")
            rows.append({
                "user_id": item.get("userId", ""),
                "email": email,
                "nama": nama,
                "role": role_label,
            })
    return rows


def reference_rows_to_lookup(reference_rows: list[dict]) -> dict[str, dict]:
    """Ubah list referensi petugas menjadi dict {userId: {nama, role, email}} untuk lookup cepat."""
    return {
        row["user_id"]: {"nama": row["nama"], "role": row["role"], "email": row["email"]}
        for row in reference_rows
        if row.get("user_id")
    }
