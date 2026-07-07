"""
fasih_client.py
================================================================
Modul untuk komunikasi dengan FASIH-SM menggunakan requests murni
(tanpa Playwright/CDP) untuk menghindari deteksi bot.

Alur kerja baru:
  1. Login MANUAL di Chrome biasa (bukan Playwright)
  2. Export cookie ke file JSON pakai cookie_exporter.js
     (jalankan di Console browser setelah login)
  3. Jalankan backend seperti biasa -- fasih_client akan load
     cookie dari file tersebut untuk semua request API

Catatan:
- Cookie Keycloak biasanya berlaku ~8 jam atau sampai browser ditutup
- Kalau dapat error 401/403, berarti cookie expired -> login ulang & export lagi
- File cookie JANGAN di-commit ke git (sudah ada di .gitignore)
"""

import json
import os
import time
from pathlib import Path
from typing import Callable, Optional

import requests
from requests import Session

FASIH_BASE = "https://fasih-sm.bps.go.id"

# Retry untuk error transient
RETRYABLE_STATUSES = (0, 502, 503, 504)
MAX_RETRY = 4
RETRY_BASE_DELAY = 2.0

LogFn = Callable[[str, str], None]

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/136.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": f"{FASIH_BASE}/",
    "Origin": FASIH_BASE,
}


def _noop_log(msg: str, level: str = "info"):
    print(f"[{level}] {msg}")


class FasihSession:
    """
    Sesi requests ke FASIH-SM menggunakan cookie yang diexport dari browser.

    Penggunaan:
        with FasihSession(cookie_file="fasih_cookies.json", log=my_log) as sess:
            period_id = sess.get_active_period_id(SURVEY_ID)
            data = sess.get_progress_by_responsibility(period_id, ROLE_ID, "Pencacah")
    """

    def __init__(self, cookie_file: str = "fasih_cookies.json",
                 log: Optional[LogFn] = None, headless: bool = False):
        self.cookie_file = cookie_file
        self.log = log or _noop_log
        # headless parameter dipertahankan agar app.py tidak perlu diubah
        # tapi tidak dipakai lagi karena tidak ada browser
        self._session: Optional[Session] = None
        self.csrf_token: Optional[str] = None

    def __enter__(self):
        self._session = requests.Session()
        self._session.headers.update(DEFAULT_HEADERS)
        self._load_cookies()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._session:
            self._session.close()
            self._session = None

    # ------------------------------------------------------------------
    # Load cookie dari file JSON
    # ------------------------------------------------------------------
    def _load_cookies(self):
        cookie_path = Path(self.cookie_file)
        if not cookie_path.exists():
            raise RuntimeError(
                f"File cookie tidak ditemukan: {self.cookie_file}\n"
                f"Ikuti langkah berikut:\n"
                f"  1. Buka Chrome, login manual ke {FASIH_BASE}\n"
                f"  2. Buka DevTools Console (F12 -> Console)\n"
                f"  3. Jalankan isi file cookie_exporter.js\n"
                f"  4. Download file JSON yang muncul dan simpan di folder backend/\n"
                f"     dengan nama '{self.cookie_file}'"
            )

        with open(cookie_path, encoding="utf-8") as f:
            cookies_data = json.load(f)

        # Format mendukung dua kemungkinan:
        # 1. Array [{name, value, domain, ...}] -- format EditThisCookie/DevTools
        # 2. Dict {name: value} -- format sederhana
        if isinstance(cookies_data, list):
            for c in cookies_data:
                self._session.cookies.set(
                    c["name"], c["value"],
                    domain=c.get("domain", ".fasih-sm.bps.go.id"),
                    path=c.get("path", "/"),
                )
                # Ambil XSRF token dari cookie (sama seperti yang dilakukan
                # fasih_crawler_picker.js milik BPS Provinsi)
                if c["name"] == "XSRF-TOKEN":
                    self.csrf_token = requests.utils.unquote(c["value"])
        elif isinstance(cookies_data, dict):
            for name, value in cookies_data.items():
                self._session.cookies.set(name, value)
                if name == "XSRF-TOKEN":
                    self.csrf_token = requests.utils.unquote(value)
        else:
            raise RuntimeError(f"Format file cookie tidak dikenali di {self.cookie_file}")

        if not self.csrf_token:
            raise RuntimeError(
                "XSRF-TOKEN tidak ditemukan di file cookie.\n"
                "Pastikan kamu sudah login ke FASIH-SM sebelum mengexport cookie."
            )

        self.log(f"Cookie berhasil dimuat dari {self.cookie_file} "
                 f"({len(self._session.cookies)} cookie).", "ok")

    # ------------------------------------------------------------------
    # Dummy login() -- tidak dipakai lagi tapi dipertahankan agar
    # app.py tidak perlu diubah (kompatibilitas mundur)
    # ------------------------------------------------------------------
    def login(self, username: str = "", password: str = "", timeout_ms: int = 60_000):
        """
        Tidak melakukan apa-apa -- cookie sudah dimuat saat __enter__.
        Method ini dipertahankan agar app.py tidak perlu diubah.
        """
        self.log("Cookie sudah dimuat dari file (login manual tidak diperlukan).", "ok")

    @property
    def headers(self) -> dict:
        if not self.csrf_token:
            raise RuntimeError("XSRF-TOKEN tidak tersedia. Pastikan cookie sudah dimuat.")
        return {
            "x-xsrf-token": self.csrf_token,
            "Content-Type": "application/json",
        }

    # ------------------------------------------------------------------
    # Helper: request dengan retry + exponential backoff
    # ------------------------------------------------------------------
    def _request_with_retry(self, method: str, url: str, label: str, **kwargs):
        # Pisahkan 'headers' dari kwargs supaya bisa di-merge dengan default session
        extra_headers = kwargs.pop("headers", {})
        merged_headers = {**self.headers, **extra_headers}

        # 'data' di Playwright berarti JSON body -- di requests pakai 'json'
        if "data" in kwargs:
            kwargs["json"] = kwargs.pop("data")

        last_status = None
        status_repr = ""
        for attempt in range(MAX_RETRY):
            try:
                resp = getattr(self._session, method)(
                    url, headers=merged_headers, timeout=60, **kwargs
                )
            except requests.RequestException as e:
                last_status = 0
                status_repr = f"koneksi gagal: {e}"
            else:
                if resp.ok:
                    return resp
                last_status = resp.status_code
                status_repr = f"HTTP {resp.status_code}"

                # Cookie expired / session habis
                if last_status in (401, 403):
                    raise RuntimeError(
                        f"Gagal {label} ({status_repr}) -- kemungkinan cookie expired.\n"
                        f"Silakan login ulang di browser dan export cookie lagi."
                    )

            if last_status not in RETRYABLE_STATUSES:
                raise RuntimeError(f"Gagal {label} ({status_repr}), tidak akan dicoba ulang.")

            if attempt < MAX_RETRY - 1:
                wait = RETRY_BASE_DELAY * (2 ** attempt)
                self.log(f"  ...{label} gagal ({status_repr}), coba lagi dalam {wait:.0f}s "
                         f"(percobaan {attempt + 1}/{MAX_RETRY})", "warn")
                time.sleep(wait)

        raise RuntimeError(f"Gagal {label} setelah {MAX_RETRY} percobaan ({status_repr}).")

    def _json(self, resp) -> dict:
        try:
            return resp.json()
        except Exception:
            raise RuntimeError(f"Response bukan JSON valid: {resp.text[:200]}")

    # ------------------------------------------------------------------
    # Survey period
    # ------------------------------------------------------------------
    def get_active_period_id(self, survey_id: str) -> str:
        resp = self._request_with_retry(
            "get",
            f"{FASIH_BASE}/app/api/survey/api/v1/survey-periods/my?surveyId={survey_id}",
            label="mengambil periode survei",
        )
        data = self._json(resp).get("data", [])
        if not data:
            raise RuntimeError("Periode aktif untuk survei ini tidak ditemukan.")
        return data[0]["id"]

    # ------------------------------------------------------------------
    # Region lookup
    # ------------------------------------------------------------------
    REGION_GROUP_ID = "a45adac1-e711-4c15-b3f9-1f30fc151565"

    def get_region_list(self, level: str, params: dict) -> list[dict]:
        query = "&".join(f"{k}={v}" for k, v in params.items())
        resp = self._request_with_retry(
            "get",
            f"{FASIH_BASE}/region/api/v1/region/{level}?{query}",
            label=f"mengambil daftar region {level}",
        )
        return self._extract_region_array(self._json(resp))

    @staticmethod
    def _extract_region_array(body) -> list[dict]:
        if isinstance(body, list):
            raw = body
        elif isinstance(body, dict):
            raw = body.get("data") if isinstance(body.get("data"), list) else None
            if raw is None:
                for v in body.values():
                    if isinstance(v, list):
                        raw = v
                        break
            raw = raw or []
        else:
            raw = []
        return [{"id": item.get("id"), "code": item.get("fullCode") or item.get("code"),
                 "name": item.get("name", "")} for item in raw]

    def get_kabupaten_id(self, kabupaten_code: str) -> Optional[str]:
        provinsi_code = kabupaten_code[:2]
        kab_list = self.get_region_list("level2", {
            "groupId": self.REGION_GROUP_ID, "level1FullCode": provinsi_code,
        })
        for kab in kab_list:
            if kab.get("code") == kabupaten_code:
                return kab.get("id")
        return None

    def build_region_lookup(self, kabupaten_code: str) -> dict[str, dict]:
        lookup: dict[str, dict] = {}
        kecamatan_list = self.get_region_list("level3", {
            "groupId": self.REGION_GROUP_ID, "level2FullCode": kabupaten_code,
        })
        for kec in kecamatan_list:
            if kec.get("code"):
                lookup[kec["code"]] = {"name": kec["name"], "level": 3}
        self.log(f"  ...{len(kecamatan_list)} kecamatan dimuat ke lookup region.", "info")
        for kec in kecamatan_list:
            if not kec.get("code"):
                continue
            kelurahan_list = self.get_region_list("level4", {
                "groupId": self.REGION_GROUP_ID, "level3FullCode": kec["code"],
            })
            for kel in kelurahan_list:
                if kel.get("code"):
                    lookup[kel["code"]] = {"name": kel["name"], "level": 4}
            time.sleep(0.1)
        self.log(f"  ...lookup region selesai, total {len(lookup)} entri.", "info")
        return lookup

    # ------------------------------------------------------------------
    # Progress report per petugas (report-progress-by-responsibility)
    # ------------------------------------------------------------------
    PROGRESS_ENDPOINT = "/analytic/api/v2/assignment/report-progress-by-responsibility"
    SIZE_CANDIDATES = (10, 5)
    PAGE_LIMIT_HINT = 95

    def _region_payload(self, region2Id=None, region3Id=None, region4Id=None) -> dict:
        return {
            "region1Id": None, "region2Id": region2Id, "region3Id": region3Id,
            "region4Id": region4Id, "region5Id": None, "region6Id": None,
            "region7Id": None, "region8Id": None, "region9Id": None, "region10Id": None,
        }

    def _probe_page_size(self, survey_period_id: str, role_id: str, region: dict) -> int:
        for size in self.SIZE_CANDIDATES:
            try:
                self._call_progress(survey_period_id, role_id, page=0, size=size, region=region)
                return size
            except RuntimeError:
                continue
        raise RuntimeError("Semua ukuran halaman (size) ditolak server.")

    def _call_progress(self, survey_period_id: str, role_id: str,
                       page: int, size: int, region: dict) -> dict:
        resp = self._request_with_retry(
            "post",
            f"{FASIH_BASE}{self.PROGRESS_ENDPOINT}",
            label=f"mengambil progress {role_id} (hal.{page})",
            data=dict(
                surveyPeriodId=survey_period_id,
                surveyRoleId=role_id,
                search="",
                target="TARGET_ONLY",
                regionSummaryLevel=6,
                page=page,
                size=size,
                region=region,
            ),
        )
        return self._json(resp)

    def _fetch_progress_pages(self, survey_period_id: str, role_id: str, size: int,
                               region: dict, label: str) -> tuple[list[dict], bool]:
        items: list[dict] = []
        page = 0
        while True:
            try:
                body = self._call_progress(survey_period_id, role_id, page, size, region)
            except RuntimeError as e:
                self.log(f"  ...{label}: berhenti di hal.{page} ({e})", "warn")
                return items, True

            data = body.get("data", {})
            content = data.get("content", [])
            if not content:
                break

            items.extend(content)
            if data.get("last", True):
                break

            page += 1
            if page >= self.PAGE_LIMIT_HINT:
                self.log(f"  ...{label}: {len(items)} item, kemungkinan kena limit", "warn")
                return items, True
            time.sleep(0.3)

        return items, False

    def get_progress_by_responsibility(self, survey_period_id: str, role_id: str,
                                        role_label: str, kabupaten_id: Optional[str] = None,
                                        kabupaten_code: Optional[str] = None) -> list[dict]:
        by_user: dict[str, dict] = {}

        def merge_item(existing: dict, new_item: dict):
            existing_regions = {r.get("regionCode"): r for r in (existing.get("regionSummary") or [])}
            for r in (new_item.get("regionSummary") or []):
                code = r.get("regionCode")
                if code not in existing_regions:
                    existing_regions[code] = r
            existing["regionSummary"] = list(existing_regions.values())

        def add_items(items: list[dict]):
            added = merged = 0
            for it in items:
                uid = it.get("userId")
                if not uid:
                    continue
                if uid not in by_user:
                    by_user[uid] = it
                    added += 1
                else:
                    merge_item(by_user[uid], it)
                    merged += 1
            return added, merged

        region_awal = self._region_payload(region2Id=kabupaten_id) if kabupaten_id else self._region_payload()
        size = self._probe_page_size(survey_period_id, role_id, region_awal)
        self.log(f"  ...ukuran halaman terdeteksi: {size} (role: {role_label})", "info")

        items, hit_limit = self._fetch_progress_pages(survey_period_id, role_id, size, region_awal, role_label)
        added, merged = add_items(items)
        self.log(f"  ...{role_label}: {added} petugas baru, {merged} digabung (tanpa drill-down)", "info")

        if not hit_limit:
            return list(by_user.values())

        if not kabupaten_code:
            self.log(f"  ...tidak bisa drill-down, kabupaten_code tidak ada.", "err")
            return list(by_user.values())

        self.log(f"Kena limit. Drill-down {role_label} per kecamatan...", "warn")
        kecamatan_list = self.get_region_list("level3", {
            "groupId": self.REGION_GROUP_ID, "level2FullCode": kabupaten_code,
        })

        for kec in kecamatan_list:
            if not kec.get("id"):
                continue
            region_kec = self._region_payload(region2Id=kabupaten_id, region3Id=kec["id"])
            items_kec, hit_limit_kec = self._fetch_progress_pages(
                survey_period_id, role_id, size, region_kec, f"{role_label}/{kec['name']}"
            )
            added_kec, merged_kec = add_items(items_kec)
            self.log(f"  ...{kec['name']}: {added_kec} baru, {merged_kec} digabung (total {len(by_user)})", "info")

            if hit_limit_kec:
                self.log(f"  ...{kec['name']} masih kena limit, drill ke kelurahan...", "warn")
                kelurahan_list = self.get_region_list("level4", {
                    "groupId": self.REGION_GROUP_ID, "level3FullCode": kec["code"],
                }) if kec.get("code") else []
                for kel in kelurahan_list:
                    if not kel.get("id"):
                        continue
                    region_kel = self._region_payload(region2Id=kabupaten_id, region3Id=kec["id"], region4Id=kel["id"])
                    items_kel, _ = self._fetch_progress_pages(
                        survey_period_id, role_id, size, region_kel, f"{role_label}/{kec['name']}/{kel['name']}"
                    )
                    added_kel, merged_kel = add_items(items_kel)
                    self.log(f"    ...{kel['name']}: {added_kel} baru, {merged_kel} digabung (total {len(by_user)})", "info")

        return list(by_user.values())

    # ------------------------------------------------------------------
    # Alokasi petugas (untuk Referensi_Petugas)
    # ------------------------------------------------------------------
    def get_all_allocations(self, survey_period_id: str, role_id: str,
                             role_name: str, page_size: int = 100) -> list[dict]:
        all_users: list[dict] = []
        page_num = 0
        while True:
            resp = self._request_with_retry(
                "get",
                f"{FASIH_BASE}/survey-user/api/v1/allocations-view/by-user"
                f"?surveyRoleId={role_id}&surveyPeriodId={survey_period_id}"
                f"&page={page_num}&size={page_size}",
                label=f"mengambil alokasi {role_name} (hal.{page_num})",
            )
            body = self._json(resp).get("data", {})
            content = body.get("content", [])
            if not content:
                break
            all_users.extend(content)
            self.log(f"  ...{role_name}: {len(all_users)} / {body.get('totalElements', '?')}", "info")
            if body.get("isLast", True):
                break
            page_num += 1
            time.sleep(0.2)
        return all_users
