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


# ----------------------------------------------------------------------
# Detail Assignment: lookup Pencacah/Pengawas berdasarkan region_code
# dari sheet "Assignments" yang sudah ada (hasil flatten_progress_report).
#
# Kenapa lewat sheet Assignments, bukan dari JSON detail assignment itu
# sendiri? Karena JSON get-by-assignment-id cuma punya info "current_user"
# (siapa yang sedang pegang assignment itu SEKARANG -- bisa Pencacah atau
# Pengawas tergantung status), bukan keduanya. Sementara di sheet
# Assignments, 1 region_code pasti muncul sebagai baris Pengawas DAN baris
# Pencacah (terpisah, sesuai desain flatten_progress_report), jadi kita
# bisa dapat nama keduanya sekaligus dari situ.
# ----------------------------------------------------------------------

def build_region_petugas_lookup(assignment_rows: list[dict]) -> dict[str, dict]:
    """
    assignment_rows: list of dict hasil action 'get_assignments' (baris mentah
      dari sheet Assignments), tiap baris diharapkan punya key:
      region_code, role ('Pengawas'/'Pencacah'), nama_petugas, email.

    Return: dict {region_code: {"pencacah": {"nama":.., "email":..},
                                  "pengawas": {"nama":.., "email":..}}}

    Catatan: 1 region_code bisa punya banyak baris (beda status: OPEN/
    SUBMITTED/APPROVED dst) -- nama petugasnya pasti sama, jadi kita cukup
    ambil baris pertama yang ditemukan per kombinasi (region_code, role).
    """
    lookup: dict[str, dict] = {}
    for row in assignment_rows:
        region_code = str(row.get("region_code") or "").strip()
        role_raw = str(row.get("role") or "").strip().lower()
        if not region_code or role_raw not in ("pengawas", "pencacah"):
            continue

        entry = lookup.setdefault(region_code, {})
        if role_raw not in entry:
            entry[role_raw] = {
                "nama": row.get("nama_petugas", "") or "",
                "email": row.get("email", "") or "",
            }
    return lookup


def flatten_assignment_detail(detail: dict, region_petugas_lookup: Optional[dict] = None) -> dict:
    """
    Ubah 1 response FasihSession.get_assignment_detail() menjadi 1 baris
    siap simpan ke Sheet Detail_Assignment.

    detail: dict 'data' dari response get-by-assignment-id
    region_petugas_lookup: hasil build_region_petugas_lookup(), opsional
      (kalau None / tidak ketemu, nama_pencacah/nama_pengawas dikosongkan)
    """
    region_petugas_lookup = region_petugas_lookup or {}

    region = detail.get("region") or {}
    level1 = region.get("level_1") or {}
    level2 = level1.get("level_2") or {}
    level3 = level2.get("level_3") or {}
    level4 = level3.get("level_4") or {}
    level5 = level4.get("level_5") or {}
    level6 = level5.get("level_6") or {}

    # region_code paling spesifik yang tersedia (idealnya level_6/SubSLS,
    # fallback ke level_5/SLS kalau level_6 kosong)
    region_code = level6.get("full_code") or level5.get("full_code") or ""

    petugas = region_petugas_lookup.get(region_code, {})
    pencacah = petugas.get("pencacah", {})
    pengawas = petugas.get("pengawas", {})

    return {
        "assignment_id": detail.get("_id", ""),
        "code_identity": detail.get("code_identity", ""),
        "nama_keluarga_bangunan_usaha": detail.get("data1", ""),
        "status_assignment": detail.get("assignment_status_alias", ""),
        "tanggal_update_status": detail.get("date_modified", ""),
        "provinsi": level1.get("name", ""),
        "kabupaten": level2.get("name", ""),
        "kecamatan": level3.get("name", ""),
        "desa_kelurahan": level4.get("name", ""),
        "sls": level5.get("name", ""),
        "subsls": level6.get("name", ""),
        "region_code": region_code,
        "nama_pencacah": pencacah.get("nama", ""),
        "email_pencacah": pencacah.get("email", ""),
        "nama_pengawas": pengawas.get("nama", ""),
        "email_pengawas": pengawas.get("email", ""),
    }
