"""
sheets_bridge.py
================================================================
Mengirim data hasil extract ke Google Apps Script Web App, yang
bertugas menuliskannya ke Google Sheets (lihat apps_script/Code.gs).

Pola ini sama dengan dashboard SE2026 yang sudah ada sebelumnya:
backend Python tidak menyentuh Google Sheets API secara langsung,
melainkan lewat Web App Apps Script sebagai jembatan.
"""

import requests


class SheetsBridgeError(RuntimeError):
    pass


class SheetsBridge:
    def __init__(self, apps_script_url: str, token: str = ""):
        self.url = apps_script_url
        self.token = token

    def _post(self, action: str, payload: dict, timeout: int = 120) -> dict:
        body = {"action": action, "token": self.token, "payload": payload}
        try:
            resp = requests.post(self.url, json=body, timeout=timeout)
        except requests.RequestException as e:
            raise SheetsBridgeError(f"Gagal menghubungi Apps Script Web App: {e}")

        if resp.status_code != 200:
            raise SheetsBridgeError(f"Apps Script merespon HTTP {resp.status_code}: {resp.text[:300]}")

        try:
            data = resp.json()
        except ValueError:
            raise SheetsBridgeError(f"Respon Apps Script bukan JSON valid: {resp.text[:300]}")

        if not data.get("success"):
            raise SheetsBridgeError(f"Apps Script melaporkan kegagalan: {data.get('message')}")

        return data

    def replace_assignments(self, rows: list[dict]) -> dict:
        """Kirim seluruh baris assignment hasil extract terbaru (akan menggantikan isi Sheet Assignments)."""
        return self._post("replace_assignments", {"rows": rows})

    def replace_petugas_reference(self, rows: list[dict]) -> dict:
        """Kirim seluruh baris referensi petugas (akan menggantikan isi Sheet Referensi_Petugas)."""
        return self._post("replace_petugas_reference", {"rows": rows})

    def append_log(self, jenis: str, jumlah: int, durasi_detik: float, status: str, keterangan: str = "") -> dict:
        return self._post("append_log", {
            "jenis": jenis,
            "jumlah": jumlah,
            "durasi_detik": round(durasi_detik, 1),
            "status": status,
            "keterangan": keterangan,
        })

    def get_last_update_info(self) -> dict:
        return self._post("get_last_update_info", {})

    def get_assignments(self) -> list[dict]:
        """
        Ambil seluruh baris yang ada di sheet Assignments saat ini.
        Dipakai untuk membangun lookup region_code -> {pencacah, pengawas}
        pada fitur Detail Assignment (lihat transform.build_region_petugas_lookup).
        """
        data = self._post("get_assignments", {})
        return data.get("data", {}).get("rows", [])

    def replace_assignment_detail(self, rows: list[dict]) -> dict:
        """Kirim seluruh baris hasil extract Detail Assignment (replace isi Sheet Detail_Assignment)."""
        return self._post("replace_assignment_detail", {"rows": rows})
