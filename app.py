"""
app.py
================================================================
Backend lokal untuk Halaman Admin SE2026 Monitor.
Dijalankan di laptop dengan koneksi VPN ForticClient aktif.

Jalankan dengan:
    python app.py
lalu buka http://localhost:5000 di browser laptop yang sama.

PENTING:
- Pastikan VPN ForticClient aktif sebelum klik tombol extract.
- File .env wajib ada (salin dari .env.example & isi kredensial).
"""

import os
import tempfile
import threading
import time
import traceback
from datetime import datetime

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

from fasih_client import FasihSession
from transform import (
    flatten_progress_report,
    build_petugas_reference,
    reference_rows_to_lookup,
    build_region_petugas_lookup,
    flatten_assignment_detail,
)
from excel_loader import load_email_to_nama, load_assignment_ids
from sheets_bridge import SheetsBridge, SheetsBridgeError

load_dotenv()

FASIH_USERNAME = os.getenv("FASIH_USERNAME", "")  # tidak dipakai lagi, dipertahankan agar .env lama tetap valid
FASIH_PASSWORD = os.getenv("FASIH_PASSWORD", "")  # tidak dipakai lagi
COOKIE_FILE = os.getenv("FASIH_COOKIE_FILE", "fasih_cookies.json")
APPS_SCRIPT_URL = os.getenv("APPS_SCRIPT_URL", "")
APPS_SCRIPT_TOKEN = os.getenv("APPS_SCRIPT_TOKEN", "")
SURVEY_ID = os.getenv("FASIH_SURVEY_ID", "a0429e96-51a5-477b-a415-485f9c153004")
KABUPATEN_CODE = os.getenv("FASIH_KABUPATEN_CODE", "1805")  # Lampung Tengah, untuk drill-down region
ROLE_ID_PENGAWAS = os.getenv("FASIH_ROLE_ID_PENGAWAS", "93bcf446-c4c1-4462-8ed0-4b0f7ae89e52")
ROLE_ID_PENCACAH = os.getenv("FASIH_ROLE_ID_PENCACAH", "6d7d919a-45e5-4779-bb87-2905b49fd31a")
EXCEL_PETUGAS_PATH = os.getenv("EXCEL_PETUGAS_PATH", "Email_dan_Nama_Petugas_SE_Lampung_Tengah.xlsx")
COOKIE_FILE = os.getenv("FASIH_COOKIE_FILE", "fasih_cookies.json")

app = Flask(__name__)

# ------------------------------------------------------------------
# State global sederhana (1 proses backend, dipakai 1 orang dari localhost)
# ------------------------------------------------------------------
state = {
    "running": False,
    "current_task": None,       # "extract_assignments" | "refresh_petugas" | "extract_assignment_detail" | None
    "logs": [],                 # list of {time, level, message}
    "last_assignment_update": None,
    "last_petugas_update": None,
    "last_assignment_count": 0,
    "last_petugas_count": 0,
    "last_detail_update": None,
    "last_detail_count": 0,
    "last_detail_errors": 0,
    "last_error": None,
}
state_lock = threading.Lock()


def log(message: str, level: str = "info"):
    entry = {"time": datetime.now().strftime("%H:%M:%S"), "level": level, "message": message}
    with state_lock:
        state["logs"].append(entry)
        state["logs"] = state["logs"][-200:]  # batasi panjang log
    print(f"[{entry['time']}] [{level}] {message}")


def set_state(**kwargs):
    with state_lock:
        state.update(kwargs)


# ------------------------------------------------------------------
# Worker: Extract Assignments
# ------------------------------------------------------------------
def _run_extract_assignments():
    t0 = time.time()
    bridge = SheetsBridge(APPS_SCRIPT_URL, APPS_SCRIPT_TOKEN)
    try:
        log("Mengambil referensi petugas terakhir dari Google Sheets...", "info")
        ref_info = bridge.get_last_update_info()
        user_lookup = reference_rows_to_lookup(ref_info.get("petugas_reference", []))
        if not user_lookup:
            log("Referensi petugas masih kosong. Jalankan 'Refresh Daftar Petugas' dahulu agar nama "
                "petugas bisa ditampilkan.", "warn")

        with FasihSession(cookie_file=COOKIE_FILE, log=log) as sess:

            log("Mengambil periode aktif survei...", "info")
            period_id = sess.get_active_period_id(SURVEY_ID)
            log(f"Period ID: {period_id}", "ok")

            log("Membangun lookup nama kecamatan/kelurahan...", "info")
            region_lookup = sess.build_region_lookup(KABUPATEN_CODE)

            log("Mencari ID kabupaten untuk mempersempit pencarian progres...", "info")
            kabupaten_id = sess.get_kabupaten_id(KABUPATEN_CODE)
            if kabupaten_id:
                log(f"Kabupaten ID ditemukan: {kabupaten_id}", "ok")
            else:
                log("Kabupaten ID tidak ditemukan, akan tarik tanpa filter wilayah awal "
                    "(lebih lambat, kemungkinan langsung drill-down).", "warn")

            log("Menarik laporan progres Pengawas...", "info")
            progress_pengawas = sess.get_progress_by_responsibility(
                period_id, ROLE_ID_PENGAWAS, "Pengawas", kabupaten_id, KABUPATEN_CODE
            )
            log(f"{len(progress_pengawas)} pengawas pada laporan progres.", "ok")

            log("Menarik laporan progres Pencacah...", "info")
            progress_pencacah = sess.get_progress_by_responsibility(
                period_id, ROLE_ID_PENCACAH, "Pencacah", kabupaten_id, KABUPATEN_CODE
            )
            log(f"{len(progress_pencacah)} pencacah pada laporan progres.", "ok")

        log("Mengolah & meratakan data (kecamatan/kelurahan/status/jumlah)...", "info")
        all_progress = progress_pengawas + progress_pencacah
        rows = flatten_progress_report(all_progress, region_lookup, user_lookup)
        log(f"{len(rows)} baris rekap dihasilkan (Pengawas & Pencacah terpisah, "
            f"penggabungan by region_code dilakukan di web monitoring).", "info")

        log(f"Mengirim {len(rows)} baris ke Google Sheets...", "info")
        bridge.replace_assignments(rows)
        log("Data rekap progres berhasil disimpan ke Google Sheets.", "ok")

        durasi = time.time() - t0
        bridge.append_log("extract_assignments", len(rows), durasi, "success")

        set_state(
            last_assignment_update=datetime.now().isoformat(timespec="seconds"),
            last_assignment_count=len(rows),
            last_error=None,
        )
        log(f"Selesai dalam {durasi:.1f} detik.", "ok")

    except Exception as e:
        durasi = time.time() - t0
        err_msg = str(e)
        log(f"GAGAL: {err_msg}", "err")
        log(traceback.format_exc(), "err")
        try:
            bridge.append_log("extract_assignments", 0, durasi, "error", err_msg)
        except Exception:
            pass
        set_state(last_error=err_msg)
    finally:
        set_state(running=False, current_task=None)


# ------------------------------------------------------------------
# Worker: Refresh Daftar Petugas
# ------------------------------------------------------------------
def _run_refresh_petugas():
    t0 = time.time()
    bridge = SheetsBridge(APPS_SCRIPT_URL, APPS_SCRIPT_TOKEN)
    try:
        log("Membaca file Excel referensi nama petugas...", "info")
        email_to_nama = load_email_to_nama(EXCEL_PETUGAS_PATH)
        log(f"{len(email_to_nama)} pasangan email-nama dimuat dari Excel.", "ok")

        with FasihSession(cookie_file=COOKIE_FILE, log=log) as sess:

            log("Mengambil periode aktif survei...", "info")
            period_id = sess.get_active_period_id(SURVEY_ID)

            log("Menarik daftar alokasi Pengawas (bisa beberapa halaman)...", "info")
            pengawas = sess.get_all_allocations(period_id, ROLE_ID_PENGAWAS, "Pengawas")
            log(f"{len(pengawas)} pengawas ditemukan.", "ok")

            log("Menarik daftar alokasi Pencacah (bisa banyak halaman, mohon tunggu)...", "info")
            pencacah = sess.get_all_allocations(period_id, ROLE_ID_PENCACAH, "Pencacah")
            log(f"{len(pencacah)} pencacah ditemukan.", "ok")

        log("Menggabungkan alokasi dengan nama dari Excel...", "info")
        reference_rows = build_petugas_reference(pengawas, pencacah, email_to_nama)
        unmatched = sum(1 for r in reference_rows if not r["nama"])
        if unmatched:
            log(f"Peringatan: {unmatched} petugas tidak ditemukan namanya di Excel (email tidak cocok).", "warn")

        log(f"Mengirim {len(reference_rows)} baris referensi petugas ke Google Sheets...", "info")
        bridge.replace_petugas_reference(reference_rows)
        log("Referensi petugas berhasil disimpan.", "ok")

        durasi = time.time() - t0
        bridge.append_log("refresh_petugas", len(reference_rows), durasi, "success")

        set_state(
            last_petugas_update=datetime.now().isoformat(timespec="seconds"),
            last_petugas_count=len(reference_rows),
            last_error=None,
        )
        log(f"Selesai dalam {durasi:.1f} detik.", "ok")

    except Exception as e:
        durasi = time.time() - t0
        err_msg = str(e)
        log(f"GAGAL: {err_msg}", "err")
        log(traceback.format_exc(), "err")
        try:
            bridge.append_log("refresh_petugas", 0, durasi, "error", err_msg)
        except Exception:
            pass
        set_state(last_error=err_msg)
    finally:
        set_state(running=False, current_task=None)


# ------------------------------------------------------------------
# Worker: Extract Detail Assignment (per assignmentId, dari file upload)
# ------------------------------------------------------------------
DETAIL_REQUEST_DELAY = float(os.getenv("FASIH_DETAIL_REQUEST_DELAY", "0.3"))


def _run_extract_assignment_detail(assignment_ids: list[str]):
    t0 = time.time()
    bridge = SheetsBridge(APPS_SCRIPT_URL, APPS_SCRIPT_TOKEN)
    rows: list[dict] = []
    errors: list[dict] = []
    try:
        log(f"Total {len(assignment_ids)} assignmentId akan diproses.", "info")

        log("Mengambil data Assignments terbaru untuk lookup nama Pencacah/Pengawas...", "info")
        try:
            assignment_rows = bridge.get_assignments()
            region_lookup = build_region_petugas_lookup(assignment_rows)
            log(f"Lookup region->petugas siap ({len(region_lookup)} region_code unik).", "ok")
        except SheetsBridgeError as e:
            region_lookup = {}
            log(f"Peringatan: gagal mengambil data Assignments untuk lookup ({e}). "
                f"Nama Pencacah/Pengawas akan kosong.", "warn")

        total = len(assignment_ids)
        with FasihSession(cookie_file=COOKIE_FILE, log=log) as sess:
            for idx, assignment_id in enumerate(assignment_ids, start=1):
                try:
                    detail = sess.get_assignment_detail(assignment_id)
                    row = flatten_assignment_detail(detail, region_lookup)
                    rows.append(row)
                    log(f"[{idx}/{total}] OK -- {row.get('nama_keluarga_bangunan_usaha', '')} "
                        f"({row.get('status_assignment', '')})", "ok")
                except Exception as e:
                    errors.append({"assignment_id": assignment_id, "error": str(e)})
                    log(f"[{idx}/{total}] GAGAL -- {assignment_id}: {e}", "err")
                time.sleep(DETAIL_REQUEST_DELAY)

        log(f"Mengirim {len(rows)} baris detail assignment ke Google Sheets...", "info")
        bridge.replace_assignment_detail(rows)
        log("Detail assignment berhasil disimpan ke Google Sheets.", "ok")

        durasi = time.time() - t0
        keterangan = f"{len(errors)} ID gagal diambil" if errors else ""
        bridge.append_log("extract_assignment_detail", len(rows), durasi, "success", keterangan)

        set_state(
            last_detail_update=datetime.now().isoformat(timespec="seconds"),
            last_detail_count=len(rows),
            last_detail_errors=len(errors),
            last_error=None,
        )
        if errors:
            log(f"Selesai dalam {durasi:.1f} detik. {len(rows)} berhasil, {len(errors)} gagal.", "warn")
        else:
            log(f"Selesai dalam {durasi:.1f} detik. Semua {len(rows)} assignment berhasil diambil.", "ok")

    except Exception as e:
        durasi = time.time() - t0
        err_msg = str(e)
        log(f"GAGAL: {err_msg}", "err")
        log(traceback.format_exc(), "err")
        try:
            bridge.append_log("extract_assignment_detail", len(rows), durasi, "error", err_msg)
        except Exception:
            pass
        set_state(last_error=err_msg)
    finally:
        set_state(running=False, current_task=None)


# ------------------------------------------------------------------
# Routes
# ------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/status")
def api_status():
    with state_lock:
        return jsonify(dict(state))


@app.route("/api/extract-assignments", methods=["POST"])
def api_extract_assignments():
    with state_lock:
        if state["running"]:
            return jsonify({"success": False, "message": "Proses lain sedang berjalan."}), 409
        state["running"] = True
        state["current_task"] = "extract_assignments"

    import os as _os
    if not _os.path.exists(COOKIE_FILE):
        set_state(running=False, current_task=None)
        return jsonify({"success": False, "message": f"File cookie tidak ditemukan: {COOKIE_FILE}. Jalankan cookie_exporter.js di browser terlebih dahulu."}), 400

    threading.Thread(target=_run_extract_assignments, daemon=True).start()
    return jsonify({"success": True, "message": "Extract assignment dimulai."})


@app.route("/api/refresh-petugas", methods=["POST"])
def api_refresh_petugas():
    with state_lock:
        if state["running"]:
            return jsonify({"success": False, "message": "Proses lain sedang berjalan."}), 409
        state["running"] = True
        state["current_task"] = "refresh_petugas"

    import os as _os
    if not _os.path.exists(COOKIE_FILE):
        set_state(running=False, current_task=None)
        return jsonify({"success": False, "message": f"File cookie tidak ditemukan: {COOKIE_FILE}. Jalankan cookie_exporter.js di browser terlebih dahulu."}), 400

    threading.Thread(target=_run_refresh_petugas, daemon=True).start()
    return jsonify({"success": True, "message": "Refresh daftar petugas dimulai."})


@app.route("/assignment-detail")
def assignment_detail_page():
    return render_template("assignment_detail.html")


@app.route("/api/extract-assignment-detail", methods=["POST"])
def api_extract_assignment_detail():
    with state_lock:
        if state["running"]:
            return jsonify({"success": False, "message": "Proses lain sedang berjalan."}), 409
        state["running"] = True
        state["current_task"] = "extract_assignment_detail"

    import os as _os
    if not _os.path.exists(COOKIE_FILE):
        set_state(running=False, current_task=None)
        return jsonify({"success": False, "message": f"File cookie tidak ditemukan: {COOKIE_FILE}. Jalankan cookie_exporter.js di browser terlebih dahulu."}), 400

    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        set_state(running=False, current_task=None)
        return jsonify({"success": False, "message": "File Excel daftar assignmentId belum diupload."}), 400

    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".xlsx")
    _os.close(tmp_fd)
    uploaded.save(tmp_path)

    try:
        assignment_ids = load_assignment_ids(tmp_path)
    except Exception as e:
        set_state(running=False, current_task=None)
        return jsonify({"success": False, "message": f"Gagal membaca file Excel: {e}"}), 400
    finally:
        try:
            _os.remove(tmp_path)
        except OSError:
            pass

    if not assignment_ids:
        set_state(running=False, current_task=None)
        return jsonify({"success": False, "message": "Tidak ada assignmentId valid ditemukan di file yang diupload."}), 400

    threading.Thread(target=_run_extract_assignment_detail, args=(assignment_ids,), daemon=True).start()
    return jsonify({"success": True, "message": f"Extract {len(assignment_ids)} detail assignment dimulai."})


if __name__ == "__main__":
    if not APPS_SCRIPT_URL:
        print("PERINGATAN: APPS_SCRIPT_URL belum diisi di .env — penyimpanan ke Sheets akan gagal.")
    app.run(host="127.0.0.1", port=5000, debug=False)
