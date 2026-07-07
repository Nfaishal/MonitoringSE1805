/**
 * code_gs_snippet_assignment_detail.gs
 * ================================================================
 * INI BUKAN FILE LENGKAP -- ini snippet untuk DIGABUNG ke Code.gs
 * yang sudah ada di Apps Script project kamu.
 *
 * Tambahkan 2 action baru ini ke switch(action) di fungsi doPost(e)
 * yang sudah ada (di mana action seperti 'replace_assignments',
 * 'replace_petugas_reference', 'get_last_update_info' ditangani).
 *
 * Asumsi (sesuaikan kalau nama berbeda di project kamu):
 * - Nama sheet sumber (sudah ada)         : "Assignments"
 * - Nama sheet baru untuk hasil fitur ini : "Detail_Assignment"
 * - Header di "Assignments" persis sama dengan output flatten_progress_report:
 *     user_id, email, nama_petugas, role, kode_kecamatan, nama_kecamatan,
 *     kode_kelurahan, nama_kelurahan, region_code, status, jumlah
 *   (boleh juga pakai header versi judul seperti "User ID", "Region Code",
 *   dst -- yang penting urutan & maknanya sama; sesuaikan nama variabel
 *   HEADER_MAP di bawah kalau header sheet kamu pakai gaya judul itu)
 */

// ----------------------------------------------------------------
// Action: get_assignments
// Return seluruh baris sheet "Assignments" sebagai array of object,
// dipakai backend Python untuk membangun lookup region_code -> petugas.
// ----------------------------------------------------------------
function handleGetAssignments() {
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName("Assignments");
  if (!sheet) {
    return { success: false, message: "Sheet 'Assignments' tidak ditemukan." };
  }

  const values = sheet.getDataRange().getValues();
  if (values.length < 2) {
    return { success: true, data: { rows: [] } };
  }

  const headerRow = values[0].map(h => normalizeHeader(h));
  const rows = [];
  for (let i = 1; i < values.length; i++) {
    const row = {};
    headerRow.forEach((key, idx) => {
      row[key] = values[i][idx];
    });
    rows.push(row);
  }

  return { success: true, data: { rows: rows } };
}

// Normalisasi header sheet -> nama field yang dipakai backend Python
// (region_code, role, nama_petugas, email, dst). Sesuaikan mapping di
// bawah ini dengan header ASLI di sheet Assignments kamu.
function normalizeHeader(header) {
  const map = {
    "User ID": "user_id",
    "user_id": "user_id",
    "Email": "email",
    "email": "email",
    "Nama Petugas": "nama_petugas",
    "nama_petugas": "nama_petugas",
    "Role": "role",
    "role": "role",
    "Kode Kecamatan": "kode_kecamatan",
    "kode_kecamatan": "kode_kecamatan",
    "Nama Kecamatan": "nama_kecamatan",
    "nama_kecamatan": "nama_kecamatan",
    "Kode Kelurahan": "kode_kelurahan",
    "kode_kelurahan": "kode_kelurahan",
    "Nama Kelurahan": "nama_kelurahan",
    "nama_kelurahan": "nama_kelurahan",
    "Region Code": "region_code",
    "region_code": "region_code",
    "Status": "status",
    "status": "status",
    "Jumlah": "jumlah",
    "jumlah": "jumlah",
  };
  return map[header] || header;
}

// ----------------------------------------------------------------
// Action: replace_assignment_detail
// payload: { rows: [ {assignment_id, code_identity, nama_keluarga_bangunan_usaha,
//   status_assignment, tanggal_update_status, provinsi, kabupaten, kecamatan,
//   desa_kelurahan, sls, subsls, region_code, nama_pencacah, email_pencacah,
//   nama_pengawas, email_pengawas}, ... ] }
//
// Mengosongkan sheet "Detail_Assignment" lalu menulis ulang semua baris
// (replace penuh, sama seperti pola replace_assignments yang sudah ada).
// Sheet akan dibuat otomatis kalau belum ada.
// ----------------------------------------------------------------
function handleReplaceAssignmentDetail(payload) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName("Detail_Assignment");
  if (!sheet) {
    sheet = ss.insertSheet("Detail_Assignment");
  }
  sheet.clear();

  const columns = [
    "assignment_id", "code_identity", "nama_keluarga_bangunan_usaha",
    "status_assignment", "tanggal_update_status",
    "provinsi", "kabupaten", "kecamatan", "desa_kelurahan", "sls", "subsls",
    "region_code", "nama_pencacah", "email_pencacah", "nama_pengawas", "email_pengawas",
  ];

  const rows = (payload && payload.rows) || [];
  const data = [columns];
  rows.forEach(r => {
    data.push(columns.map(col => (r[col] !== undefined && r[col] !== null) ? r[col] : ""));
  });

  if (data.length > 0) {
    sheet.getRange(1, 1, data.length, columns.length).setValues(data);
  }
  sheet.setFrozenRows(1);

  return { success: true, message: `Tersimpan ${rows.length} baris ke Detail_Assignment.` };
}

// ----------------------------------------------------------------
// CONTOH integrasi ke switch(action) yang sudah ada di doPost(e):
//
//   switch (action) {
//     // ... case-case lain yang sudah ada ...
//     case "get_assignments":
//       result = handleGetAssignments();
//       break;
//     case "replace_assignment_detail":
//       result = handleReplaceAssignmentDetail(payload);
//       break;
//   }
// ----------------------------------------------------------------
