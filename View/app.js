/**
 * SE2026 Monitor — Web Monitoring Publik
 * ================================================================
 * Fetch data dari Apps Script Web App (action=get_assignments),
 * lalu olah & render semuanya di browser (filter, grafik, podium, tabel).
 */

// ============================================================
// KONFIGURASI — ganti URL ini sesuai deployment Apps Script kamu
// ============================================================
const APPS_SCRIPT_URL = 'https://script.google.com/macros/s/AKfycbyv39n6CyVjX8biOtzcF7XAchc2z_sB9MHe835vTKwTWKJ3AZSvHsDpou2mSr5ZaEycig/exec';

const STATUS_COLOR = {
  'OPEN': '#60a5fa',
  'DRAFT': '#fb923c',
  'SUBMITTED BY Pencacah': '#38bdf8',
  'SUBMITTED BY Pengawas': '#38bdf8',
  'APPROVED BY Pengawas': '#4ade80',
  'REJECTED BY Pengawas': '#f87171',
  'REVOKED BY Pengawas': '#c084fc',
};
function statusColor(status) {
  return STATUS_COLOR[status] || '#94a3b8';
}

// ============================================================
// Baca CSS variable yang sedang aktif (ikut tema light/dark saat ini)
// Dipakai supaya warna Chart.js (yang di-generate sebagai nilai statis,
// bukan CSS) tetap mengikuti tema tanpa perlu di-hardcode dua kali.
// ============================================================
function cssVar(name, fallback) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

function chartTickColors() {
  return {
    gridLine: cssVar('--chart-grid-line', 'rgba(40,57,90,0.5)'),
    axisLabel: cssVar('--ink-faint', '#9aa7bd'),
    axisLabelStrong: cssVar('--ink', '#e8e3d8'),
    legendLabel: cssVar('--ink-dim', '#9aa7bd'),
  };
}

// ============================================================
// STATE GLOBAL
// ============================================================
const state = {
  raw: null,            // { columns, data: {col: [...]}, row_count, updated_at }
  rows: [],              // array-of-object hasil konversi dari columnar
  filtered: [],           // hasil setelah filter kecamatan/kelurahan/role
  kecamatanList: [],       // [{code, name}]
  kelurahanByKecamatan: {}, // { kode_kecamatan: [{code, name}] }
  statusList: [],          // daftar status unik, untuk dropdown filter tabel
  filters: { kecamatan: '', kelurahan: '', role: 'Pencacah' },
  tableSort: { key: 'jumlah', dir: 'desc' },
  tableSearch: '',
  tableStatus: '',
  podiumTopN: 3,
  podiumIncludeDraft: false,
  podiumIncludeRejected: false,
  tablePage: 0,
  tablePageSize: 100,
  charts: { kecamatan: null, status: null },
};

// ============================================================
// FETCH & KONVERSI DATA
// ============================================================
async function loadData() {
  setLoadingMsg('Menghubungi Apps Script...');
  const url = APPS_SCRIPT_URL + (APPS_SCRIPT_URL.includes('?') ? '&' : '?') + 'action=get_assignments';

  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`Gagal memuat data (HTTP ${resp.status}). Periksa URL Apps Script.`);
  }

  setLoadingMsg('Mengurai data assignment...');
  const json = await resp.json();
  if (!json.success) {
    throw new Error(json.message || 'Apps Script melaporkan kegagalan.');
  }

  state.raw = json;
  state.rows = columnarToRows(json.columns, json.data);

  setLoadingMsg('Membangun daftar wilayah...');
  buildRegionLists();

  return json;
}

function normalizeCode(v) {
  // Toleran terhadap kode yang ter-load sebagai number (mis. dari Google
  // Sheets yang otomatis mendeteksi kolom sebagai angka) maupun string
  // dengan whitespace tersisa. Selalu disamakan ke string bersih.
  if (v === null || v === undefined) return '';
  return String(v).trim();
}

const CODE_COLUMNS = new Set(['kode_kecamatan', 'kode_kelurahan', 'region_code']);

// ============================================================
// Kode SLS & Sub SLS = 6 digit terakhir region_code.
// 4 digit pertama dari 6 digit itu -> kode SLS, 2 digit terakhir -> kode Sub SLS.
// ============================================================
function parseSlsFromRegionCode(regionCode) {
  const code = normalizeCode(regionCode);
  if (code.length < 6) return { sls: '', subSls: '' };
  const last6 = code.slice(-6);
  return { sls: last6.slice(0, 4), subSls: last6.slice(4, 6) };
}

function columnarToRows(columns, data) {
  if (!data || !columns || columns.length === 0) return [];
  const n = data[columns[0]] ? data[columns[0]].length : 0;
  const rows = new Array(n);
  for (let i = 0; i < n; i++) {
    const row = {};
    for (const col of columns) {
      const val = data[col][i];
      // Kolom kode wilayah selalu dinormalisasi jadi string bersih sejak
      // awal, supaya tidak ada mismatch tipe data (number vs string) di
      // titik manapun yang membandingkannya nanti (filter, dropdown, dll).
      // Ini juga melindungi dari kasus Google Sheets yang otomatis
      // mendeteksi kolom kode sebagai angka (kehilangan leading zero, dst).
      row[col] = CODE_COLUMNS.has(col) ? normalizeCode(val) : val;
    }
    rows[i] = row;
  }
  return rows;
}

function buildRegionLists() {
  const kecMap = new Map(); // kode_kecamatan -> nama
  const kelByKec = new Map(); // kode_kecamatan -> Map(kode_kelurahan -> nama)
  const statusSet = new Set();

  for (const r of state.rows) {
    if (r.kode_kecamatan && !kecMap.has(r.kode_kecamatan)) {
      kecMap.set(r.kode_kecamatan, r.nama_kecamatan || r.kode_kecamatan);
    }
    if (r.kode_kecamatan && r.kode_kelurahan) {
      if (!kelByKec.has(r.kode_kecamatan)) kelByKec.set(r.kode_kecamatan, new Map());
      const m = kelByKec.get(r.kode_kecamatan);
      if (!m.has(r.kode_kelurahan)) {
        m.set(r.kode_kelurahan, r.nama_kelurahan || r.kode_kelurahan);
      }
    }
    if (r.status) statusSet.add(r.status);
  }

  state.kecamatanList = [...kecMap.entries()]
    .map(([code, name]) => ({ code, name }))
    .sort((a, b) => a.name.localeCompare(b.name));

  state.kelurahanByKecamatan = {};
  for (const [kecCode, kelMap] of kelByKec.entries()) {
    state.kelurahanByKecamatan[kecCode] = [...kelMap.entries()]
      .map(([code, name]) => ({ code, name }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  state.statusList = [...statusSet].sort();
}

// ============================================================
// FILTER
// ============================================================
function applyFilters() {
  const { kecamatan, kelurahan, role } = state.filters;
  state.filtered = state.rows.filter(r => {
    if (kecamatan && normalizeCode(r.kode_kecamatan) !== kecamatan) return false;
    if (kelurahan && normalizeCode(r.kode_kelurahan) !== kelurahan) return false;
    if (role && r.role !== role) return false;
    return true;
  });
}

// ============================================================
// AGREGASI: ringkasan
// ============================================================
function computeSummary() {
  const rows = state.filtered;
  const pencacahIds = new Set();
  const pengawasIds = new Set();
  const statusTotals = {};
  let totalAssignment = 0;

  for (const r of rows) {
    if (r.role === 'Pencacah') pencacahIds.add(r.user_id);
    if (r.role === 'Pengawas') pengawasIds.add(r.user_id);
    const jml = Number(r.jumlah) || 0;
    totalAssignment += jml;
    statusTotals[r.status] = (statusTotals[r.status] || 0) + jml;
  }

  const openTotal = statusTotals['OPEN'] || 0;
  const draftTotal = statusTotals['DRAFT'] || 0;

  return {
    totalAssignment,
    totalPencacah: pencacahIds.size,
    totalPengawas: pengawasIds.size,
    statusTotals,
    processedAssignment: totalAssignment - openTotal - draftTotal,
  };
}

// ============================================================
// AGREGASI: progres per kecamatan (basis Pencacah, exclude OPEN utk fokus progres riil)
// ============================================================
function computeProgresKecamatan() {
  const rows = state.filtered.filter(r => r.role === 'Pencacah');
  const byKec = new Map(); // kode_kecamatan -> { nama, total, byStatus: {} }

  for (const r of rows) {
    const key = r.kode_kecamatan;
    if (!byKec.has(key)) {
      byKec.set(key, { nama: r.nama_kecamatan || key, total: 0, byStatus: {} });
    }
    const entry = byKec.get(key);
    const jml = Number(r.jumlah) || 0;
    entry.total += jml;
    entry.byStatus[r.status] = (entry.byStatus[r.status] || 0) + jml;
  }

  return [...byKec.values()].sort((a, b) => b.total - a.total);
}

// ============================================================
// LOOKUP: region_code -> nama pengawas (untuk tooltip podium)
// Dibangun dari baris Role=Pengawas pada filter yang sama. Satu
// region_code idealnya dipegang tepat 1 pengawas (lihat catatan di
// README), tapi lookup ini toleran: jika ada >1, yang pertama dipakai.
// ============================================================
function buildPengawasByRegion() {
  // PENTING: sengaja TIDAK pakai state.filtered di sini, karena filter Role
  // (mis. default "Pencacah saja") akan membuang seluruh baris Pengawas
  // sebelum sempat dipakai sebagai lookup. Podium butuh lintas-role: basis
  // perhitungan dari Pencacah, tapi nama+email Pengawas tetap perlu
  // di-resolve. Filter wilayah (kecamatan/kelurahan) tetap diterapkan
  // secara manual di sini supaya tooltip konsisten dengan konteks yang
  // sedang dilihat user.
  const { kecamatan, kelurahan } = state.filters;
  const rows = state.rows.filter(r => {
    if (r.role !== 'Pengawas') return false;
    if (kecamatan && normalizeCode(r.kode_kecamatan) !== kecamatan) return false;
    if (kelurahan && normalizeCode(r.kode_kelurahan) !== kelurahan) return false;
    return true;
  });

  const map = new Map(); // region_code -> { nama, email }
  for (const r of rows) {
    if (r.region_code && !map.has(r.region_code)) {
      map.set(r.region_code, { nama: r.nama_petugas || '(tanpa nama)', email: r.email || '' });
    }
  }
  return map;
}

// ============================================================
// AGREGASI: Top N / Bottom N Pencacah
// Basis penghitungan SELALU mengeluarkan status OPEN (belum dikerjakan).
// DRAFT dan REJECTED BY Pengawas dikeluarkan secara default juga, kecuali
// checkbox "Sertakan ..." terkait dicentang oleh user.
// ============================================================
function getPodiumExcludedStatuses() {
  const excluded = new Set(['OPEN']);
  if (!state.podiumIncludeDraft) excluded.add('DRAFT');
  if (!state.podiumIncludeRejected) excluded.add('REJECTED BY Pengawas');
  return excluded;
}

function computeAllPencacahRanking() {
  const rows = state.filtered.filter(r => r.role === 'Pencacah');
  const excludedStatuses = getPodiumExcludedStatuses();
  const byUser = new Map(); // user_id -> { nama, email, kecamatan, kelurahan, total, regionCodes:Set }

  // Pastikan SEMUA pencacah yang muncul di filter ini terdaftar (termasuk yang
  // total terhitungnya 0), supaya bottom-N / ranking lengkap bisa menyertakan
  // yang "belum mulai".
  for (const r of rows) {
    const key = r.user_id;
    if (!byUser.has(key)) {
      byUser.set(key, {
        nama: r.nama_petugas || '(tanpa nama)',
        email: r.email || '',
        kecamatan: r.nama_kecamatan || '',
        kelurahan: r.nama_kelurahan || '',
        total: 0,
        regionCodes: new Set(),
      });
    }
    const entry = byUser.get(key);
    if (r.region_code) entry.regionCodes.add(r.region_code);
    if (!excludedStatuses.has(r.status)) {
      entry.total += Number(r.jumlah) || 0;
    }
  }

  // Resolve nama + email pengawas untuk tiap pencacah lewat region_code yang
  // sama. Satu pencacah bisa punya >1 wilayah -> bisa >1 pengawas; dikumpulkan
  // sebagai daftar unik supaya tooltip/tabel tetap akurat untuk semua kasus.
  const pengawasByRegion = buildPengawasByRegion();
  return [...byUser.values()].map(entry => {
    const pengawasSet = new Map(); // nama -> email, dedup by nama
    for (const code of entry.regionCodes) {
      const info = pengawasByRegion.get(code);
      if (info) pengawasSet.set(info.nama, info.email);
    }
    return {
      nama: entry.nama,
      email: entry.email,
      kecamatan: entry.kecamatan,
      kelurahan: entry.kelurahan,
      total: entry.total,
      pengawasList: [...pengawasSet.entries()].map(([nama, email]) => ({ nama, email })),
    };
  });
}

function computeRankingPencacah(topN = 3) {
  const all = computeAllPencacahRanking();

  const sortedDesc = [...all].sort((a, b) => b.total - a.total);
  const sortedAsc = [...all].sort((a, b) => a.total - b.total);

  // Jika top-N dan bottom-N saling overtap (total pencacah <= 2*N), potong
  // di tengah supaya orang yang sama tidak muncul dobel di kedua panel.
  const n = Math.min(topN, all.length);
  const overlapGuard = Math.min(n, Math.ceil(all.length / 2));

  return {
    top: sortedDesc.slice(0, overlapGuard),
    bottom: sortedAsc.slice(0, overlapGuard),
  };
}

// ============================================================
// RENDER: ringkasan kartu
// ============================================================
function renderSummary() {
  const s = computeSummary();
  const grid = document.getElementById('summaryGrid');

  const approved = s.statusTotals['APPROVED BY Pengawas'] || 0;
  const pct = s.totalAssignment > 0 ? ((approved / s.totalAssignment) * 100).toFixed(1) : '0.0';

  const processedPct = s.totalAssignment > 0 ? ((s.processedAssignment / s.totalAssignment) * 100).toFixed(1) : '0.0';

  grid.innerHTML = `
    <div class="summary-card">
      <div class="label">Total Assignment</div>
      <div class="value">${formatNumber(s.totalAssignment)}</div>
      <div class="sub">Pengawas + Pencacah</div>
    </div>
    <div class="summary-card">
      <div class="label">Pencacah Aktif</div>
      <div class="value">${formatNumber(s.totalPencacah)}</div>
      <div class="sub">sesuai filter saat ini</div>
    </div>
    <div class="summary-card">
      <div class="label">Progres Submitted Assignments</div>
      <div class="value">${processedPct}%</div>
      <div class="sub">${formatNumber(s.processedAssignment)} dari ${formatNumber(s.totalAssignment)} assignment</div>
    </div>
    <div class="summary-card">
      <div class="label">Approved by Pengawas</div>
      <div class="value">${pct}%</div>
      <div class="sub">${formatNumber(approved)} dari ${formatNumber(s.totalAssignment)}</div>
    </div>
  `;
}

function renderSidebarStats() {
  const s = computeSummary();
  const el = document.getElementById('sidebarStats');
  const entries = Object.entries(s.statusTotals).sort((a, b) => b[1] - a[1]);

  el.innerHTML = entries.map(([status, count]) => `
    <div class="mini-stat">
      <span class="label">${escapeHtml(status)}</span>
      <span class="value">${formatNumber(count)}</span>
    </div>
  `).join('') || '<div class="mini-stat"><span class="label">Tidak ada data</span></div>';
}

// ============================================================
// RENDER: grafik
// ============================================================
function renderChartKecamatan() {
  const data = computeProgresKecamatan().slice(0, 15); // top 15 biar tetap terbaca
  const ctx = document.getElementById('chartKecamatan');
  const colors = chartTickColors();

  const statuses = ['APPROVED BY Pengawas', 'SUBMITTED BY Pencacah', 'DRAFT', 'OPEN', 'REJECTED BY Pengawas', 'REVOKED BY Pengawas'];
  const datasets = statuses.map(status => ({
    label: status,
    data: data.map(d => d.byStatus[status] || 0),
    backgroundColor: statusColor(status),
    stack: 'a',
  }));

  if (state.charts.kecamatan) state.charts.kecamatan.destroy();
  state.charts.kecamatan = new Chart(ctx, {
    type: 'bar',
    data: { labels: data.map(d => d.nama), datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      indexAxis: 'y',
      scales: {
        x: { stacked: true, grid: { color: colors.gridLine }, ticks: { color: colors.axisLabel, font: { family: 'JetBrains Mono', size: 10 } } },
        y: { stacked: true, grid: { display: false }, ticks: { color: colors.axisLabelStrong, font: { family: 'Public Sans', size: 11 } } },
      },
      plugins: {
        legend: { display: false },
        tooltip: {
          titleFont: { family: 'Public Sans' },
          bodyFont: { family: 'Public Sans' },
          callbacks: {
            label: (ctx) => {
              const rowTotal = ctx.chart.data.datasets.reduce((sum, ds) => sum + (ds.data[ctx.dataIndex] || 0), 0);
              const value = ctx.parsed.x;
              const pct = rowTotal > 0 ? ((value / rowTotal) * 100).toFixed(1) : '0.0';
              return `${ctx.dataset.label}: ${formatNumber(value)} (${pct}%)`;
            },
          },
        },
      },
    },
  });
}

function renderChartStatus() {
  const s = computeSummary();
  const entries = Object.entries(s.statusTotals).sort((a, b) => b[1] - a[1]);
  const ctx = document.getElementById('chartStatus');
  const colors = chartTickColors();
  const total = entries.reduce((sum, e) => sum + e[1], 0);

  if (state.charts.status) state.charts.status.destroy();
  state.charts.status = new Chart(ctx, {
    type: 'doughnut',
    data: {
      labels: entries.map(e => e[0]),
      datasets: [{
        data: entries.map(e => e[1]),
        backgroundColor: entries.map(e => statusColor(e[0])),
        borderWidth: 0,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          position: 'bottom',
          labels: { color: colors.legendLabel, font: { family: 'Public Sans', size: 10.5 }, boxWidth: 12, padding: 10 },
        },
        tooltip: {
          titleFont: { family: 'Public Sans' },
          bodyFont: { family: 'Public Sans' },
          callbacks: {
            label: (ctx) => {
              const value = ctx.parsed;
              const pct = total > 0 ? ((value / total) * 100).toFixed(1) : '0.0';
              return `${ctx.label}: ${formatNumber(value)} (${pct}%)`;
            },
          },
        },
      },
    },
  });
}

// ============================================================
// RENDER: podium
// ============================================================
function renderPodium() {
  const topN = state.podiumTopN || 3;
  const { top, bottom } = computeRankingPencacah(topN);

  renderPodiumSectionTitle();

  const topDesc = document.getElementById('podiumTopDesc');
  const bottomDesc = document.getElementById('podiumBottomDesc');
  if (topDesc) topDesc.textContent = `${top.length} pencacah dengan jumlah assignment terbanyak`;
  if (bottomDesc) bottomDesc.textContent = `${bottom.length} pencacah dengan jumlah assignment tersedikit`;

  renderPodiumList('podiumTop', top, 'top');
  renderPodiumList('podiumBottom', bottom, 'bottom');
}

function renderPodiumSectionTitle() {
  const el = document.getElementById('podiumSectionTitle');
  if (!el) return;
  const parts = ['APPROVED', 'SUBMITTED', 'REVOKED'];
  if (state.podiumIncludeDraft) parts.push('DRAFT');
  if (state.podiumIncludeRejected) parts.push('REJECTED');
  el.textContent = `Papan Peringkat Pencacah · ${parts.join(', ')}`;
}

function renderPodiumList(elId, list, kind) {
  const el = document.getElementById(elId);
  if (list.length === 0) {
    el.innerHTML = '<div class="podium-empty">Tidak ada data pencacah pada filter ini.</div>';
    return;
  }
  el.innerHTML = list.map((p, i) => {
    const pengawasText = p.pengawasList.length > 0
      ? p.pengawasList.map(pg => pg.email ? `${pg.nama} (${pg.email})` : pg.nama).join('; ')
      : 'Pengawas tidak teridentifikasi';
    return `
    <div class="podium-row"
         data-tooltip-name="${escapeHtml(p.nama)}"
         data-tooltip-email="${escapeHtml(p.email || '—')}"
         data-tooltip-pengawas="${escapeHtml(pengawasText)}"
         data-tooltip-kecamatan="${escapeHtml(p.kecamatan || '—')}"
         data-tooltip-kelurahan="${escapeHtml(p.kelurahan || '—')}">
      <div class="podium-rank">${i + 1}</div>
      <div>
        <div class="podium-name">${escapeHtml(p.nama)}</div>
        <div class="podium-region">${escapeHtml(p.kecamatan)}${p.kelurahan ? ' · ' + escapeHtml(p.kelurahan) : ''}</div>
      </div>
      <div class="podium-count">${formatNumber(p.total)}<span class="unit">assignment</span></div>
    </div>
  `;
  }).join('');

  attachPodiumTooltipEvents(el);
}

// ============================================================
// TOOLTIP HOVER untuk baris podium (email + nama pengawas + kecamatan/kelurahan)
// ============================================================
let tooltipEl = null;

function ensureTooltipEl() {
  if (tooltipEl) return tooltipEl;
  tooltipEl = document.createElement('div');
  tooltipEl.className = 'podium-tooltip';
  document.body.appendChild(tooltipEl);
  return tooltipEl;
}

function attachHoverTooltipEvents(container, rowSelector, buildTooltipHtml) {
  const tip = ensureTooltipEl();

  container.querySelectorAll(rowSelector).forEach(row => {
    row.addEventListener('mouseenter', () => {
      tip.innerHTML = buildTooltipHtml(row);
      tip.classList.add('visible');
    });

    row.addEventListener('mousemove', (e) => {
      positionTooltip(tip, e.clientX, e.clientY);
    });

    row.addEventListener('mouseleave', () => {
      tip.classList.remove('visible');
    });
  });
}

function attachPodiumTooltipEvents(container) {
  attachHoverTooltipEvents(container, '.podium-row', row => {
    const { tooltipName, tooltipEmail, tooltipPengawas, tooltipKecamatan, tooltipKelurahan } = row.dataset;
    return `
      <div class="tt-title">${escapeHtml(tooltipName)}</div>
      <div class="tt-row"><span>Email</span><strong>${escapeHtml(tooltipEmail)}</strong></div>
      <div class="tt-row"><span>Pengawas</span><strong>${escapeHtml(tooltipPengawas)}</strong></div>
      <div class="tt-row"><span>Kecamatan</span><strong>${escapeHtml(tooltipKecamatan)}</strong></div>
      <div class="tt-row"><span>Kelurahan</span><strong>${escapeHtml(tooltipKelurahan)}</strong></div>
    `;
  });
}

function attachDetailTableTooltipEvents(container) {
  attachHoverTooltipEvents(container, 'tr', row => {
    const { tooltipName, tooltipPengawas, tooltipSls, tooltipSubsls } = row.dataset;
    return `
      <div class="tt-title">${escapeHtml(tooltipName)}</div>
      <div class="tt-row"><span>Pengawas</span><strong>${escapeHtml(tooltipPengawas)}</strong></div>
      <div class="tt-row"><span>Kode SLS</span><strong>${escapeHtml(tooltipSls)}</strong></div>
      <div class="tt-row"><span>Kode Sub SLS</span><strong>${escapeHtml(tooltipSubsls)}</strong></div>
    `;
  });
}

function positionTooltip(tip, x, y) {
  const offset = 16;
  const rect = tip.getBoundingClientRect();
  let left = x + offset;
  let top = y + offset;

  if (left + rect.width > window.innerWidth - 12) {
    left = x - rect.width - offset;
  }
  if (top + rect.height > window.innerHeight - 12) {
    top = y - rect.height - offset;
  }

  tip.style.left = `${left}px`;
  tip.style.top = `${top}px`;
}

// ============================================================
// RENDER: tabel detail
// ============================================================
function getTableRows() {
  let rows = state.filtered;

  if (state.tableStatus) {
    rows = rows.filter(r => r.status === state.tableStatus);
  }

  if (state.tableSearch) {
    const q = state.tableSearch.toLowerCase();
    rows = rows.filter(r =>
      (r.nama_petugas || '').toLowerCase().includes(q) ||
      (r.email || '').toLowerCase().includes(q) ||
      (r.nama_kecamatan || '').toLowerCase().includes(q) ||
      (r.nama_kelurahan || '').toLowerCase().includes(q) ||
      (r.status || '').toLowerCase().includes(q)
    );
  }

  const { key, dir } = state.tableSort;
  const sorted = [...rows].sort((a, b) => {
    let va = a[key], vb = b[key];
    if (key === 'jumlah') { va = Number(va) || 0; vb = Number(vb) || 0; }
    else { va = (va || '').toString().toLowerCase(); vb = (vb || '').toString().toLowerCase(); }
    if (va < vb) return dir === 'asc' ? -1 : 1;
    if (va > vb) return dir === 'asc' ? 1 : -1;
    return 0;
  });

  // Lengkapi tiap baris dengan info pengawas (lewat region_code yang sama)
  // dan kode SLS/Sub SLS (6 digit terakhir region_code), supaya bisa
  // dipakai sama-sama oleh tooltip hover dan file export.
  const pengawasByRegion = buildPengawasByRegion();
  return sorted.map(r => {
    const pengawas = pengawasByRegion.get(r.region_code);
    const { sls, subSls } = parseSlsFromRegionCode(r.region_code);
    return {
      ...r,
      pengawas_nama: pengawas ? pengawas.nama : '',
      pengawas_email: pengawas ? pengawas.email : '',
      kode_sls: sls,
      kode_subsls: subSls,
    };
  });
}

function renderTable() {
  const allRows = getTableRows();
  const totalPages = Math.max(1, Math.ceil(allRows.length / state.tablePageSize));
  state.tablePage = Math.min(state.tablePage, totalPages - 1);

  const start = state.tablePage * state.tablePageSize;
  const pageRows = allRows.slice(start, start + state.tablePageSize);

  const tbody = document.getElementById('tableBody');
  tbody.innerHTML = pageRows.map(r => {
    const pengawasText = r.pengawas_nama
      ? (r.pengawas_email ? `${r.pengawas_nama} (${r.pengawas_email})` : r.pengawas_nama)
      : 'Pengawas tidak teridentifikasi';
    return `
    <tr
      data-tooltip-name="${escapeHtml(r.nama_petugas || '—')}"
      data-tooltip-pengawas="${escapeHtml(pengawasText)}"
      data-tooltip-sls="${escapeHtml(r.kode_sls || '—')}"
      data-tooltip-subsls="${escapeHtml(r.kode_subsls || '—')}">
      <td><span class="role-pill">${escapeHtml(r.role)}</span></td>
      <td>${escapeHtml(r.nama_petugas || '—')}</td>
      <td style="color:var(--ink-faint)">${escapeHtml(r.email || '—')}</td>
      <td>${escapeHtml(r.nama_kecamatan || '—')}</td>
      <td>${escapeHtml(r.nama_kelurahan || '—')}</td>
      <td><span class="badge" style="background:${statusColor(r.status)}22;color:${statusColor(r.status)}">${escapeHtml(r.status)}</span></td>
      <td style="font-family:var(--font-mono);text-align:right">${formatNumber(r.jumlah)}</td>
    </tr>
  `;
  }).join('');

  attachDetailTableTooltipEvents(tbody);

  document.getElementById('tableCount').textContent = `${formatNumber(allRows.length)} baris`;
  document.getElementById('pageInfo').textContent = `Halaman ${state.tablePage + 1} dari ${totalPages}`;
  document.getElementById('btnPrevPage').disabled = state.tablePage === 0;
  document.getElementById('btnNextPage').disabled = state.tablePage >= totalPages - 1;

  // update arrow indicator pada header
  document.querySelectorAll('#detailTableWrap thead th').forEach(th => {
    const arrow = th.querySelector('.arrow');
    if (th.dataset.key === state.tableSort.key) {
      arrow.textContent = state.tableSort.dir === 'asc' ? '▲' : '▼';
    } else {
      arrow.textContent = '';
    }
  });
}

// ============================================================
// RENDER: filter dropdown
// ============================================================
function renderKecamatanOptions() {
  const sel = document.getElementById('filterKecamatan');
  const current = state.filters.kecamatan;
  sel.innerHTML = '<option value="">Semua kecamatan</option>' +
    state.kecamatanList.map(k => `<option value="${k.code}">${escapeHtml(k.name)}</option>`).join('');
  sel.value = current;
}

function renderKelurahanOptions() {
  const sel = document.getElementById('filterKelurahan');
  const kecCode = state.filters.kecamatan;
  const list = kecCode ? (state.kelurahanByKecamatan[kecCode] || []) : [];
  sel.innerHTML = '<option value="">Semua kelurahan</option>' +
    list.map(k => `<option value="${k.code}">${escapeHtml(k.name)}</option>`).join('');
  sel.disabled = !kecCode;
  sel.value = state.filters.kelurahan;
}

function renderTableStatusOptions() {
  const sel = document.getElementById('filterTableStatus');
  if (!sel) return;
  const current = state.tableStatus;
  sel.innerHTML = '<option value="">Semua status</option>' +
    state.statusList.map(s => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join('');
  sel.value = current;
}

// ============================================================
// RENDER ALL
// ============================================================
function safeRender(fn, label) {
  try {
    fn();
  } catch (err) {
    console.error(`Gagal merender ${label}:`, err);
  }
}

function renderAll() {
  applyFilters();
  safeRender(renderSummary, 'ringkasan');
  safeRender(renderSidebarStats, 'statistik sidebar');
  safeRender(renderChartKecamatan, 'grafik kecamatan');
  safeRender(renderChartStatus, 'grafik status');
  safeRender(renderPodium, 'papan peringkat');
  state.tablePage = 0;
  safeRender(renderTable, 'tabel detail');
}

// ============================================================
// EVENT HANDLERS
// ============================================================
function setupEvents() {
  document.getElementById('filterKecamatan').addEventListener('change', e => {
    state.filters.kecamatan = e.target.value;
    state.filters.kelurahan = '';
    renderKelurahanOptions();
    renderAll();
  });

  document.getElementById('filterKelurahan').addEventListener('change', e => {
    state.filters.kelurahan = e.target.value;
    renderAll();
  });

  document.getElementById('filterRole').addEventListener('change', e => {
    state.filters.role = e.target.value;
    renderAll();
  });

  document.getElementById('btnReset').addEventListener('click', () => {
    state.filters = { kecamatan: '', kelurahan: '', role: 'Pencacah' };
    document.getElementById('filterKecamatan').value = '';
    document.getElementById('filterRole').value = 'Pencacah';
    renderKelurahanOptions();
    renderAll();
  });

  document.getElementById('tableSearch').addEventListener('input', e => {
    state.tableSearch = e.target.value;
    state.tablePage = 0;
    renderTable();
  });

  const statusEl = document.getElementById('filterTableStatus');
  if (statusEl) {
    statusEl.addEventListener('change', e => {
      state.tableStatus = e.target.value;
      state.tablePage = 0;
      renderTable();
    });
  }

  const podiumTopNEl = document.getElementById('filterPodiumTopN');
  if (podiumTopNEl) {
    podiumTopNEl.addEventListener('change', e => {
      state.podiumTopN = Number(e.target.value) || 3;
      renderPodium();
    });
  }

  const includeDraftEl = document.getElementById('includeDraft');
  if (includeDraftEl) {
    includeDraftEl.addEventListener('change', e => {
      state.podiumIncludeDraft = e.target.checked;
      renderPodium();
    });
  }

  const includeRejectedEl = document.getElementById('includeRejected');
  if (includeRejectedEl) {
    includeRejectedEl.addEventListener('change', e => {
      state.podiumIncludeRejected = e.target.checked;
      renderPodium();
    });
  }

  setupExportDropdown('exportDropdown', 'btnExportToggle', 'exportMenu', {
    csv: exportTableToCsv,
    xlsx: exportTableToXlsx,
  });

  const themeBtn = document.getElementById('btnThemeToggle');
  if (themeBtn) {
    themeBtn.addEventListener('click', toggleTheme);
  }

  document.querySelectorAll('#detailTableWrap thead th').forEach(th => {
    th.addEventListener('click', () => {
      const key = th.dataset.key;
      if (state.tableSort.key === key) {
        state.tableSort.dir = state.tableSort.dir === 'asc' ? 'desc' : 'asc';
      } else {
        state.tableSort = { key, dir: key === 'jumlah' ? 'desc' : 'asc' };
      }
      renderTable();
    });
  });

  document.getElementById('btnPrevPage').addEventListener('click', () => {
    if (state.tablePage > 0) { state.tablePage--; renderTable(); }
  });

  document.getElementById('btnNextPage').addEventListener('click', () => {
    state.tablePage++; renderTable();
  });

  setupExportDropdown('rankingExportDropdown', 'btnRankingExportToggle', 'rankingExportMenu', {
    csv: exportRankingToCsv,
    xlsx: exportRankingToXlsx,
  });
}

// ============================================================
// RANKING LENGKAP PENCACAH (data dihitung & diurutkan hanya saat
// tombol download diklik — tidak ada render tabel di halaman, supaya
// tidak membebani performa)
// ============================================================
function getFullRankingExportRows() {
  const all = computeAllPencacahRanking();
  const sortedDesc = [...all].sort((a, b) => b.total - a.total);
  return sortedDesc.map((r, i) => ({ ...r, rank: i + 1 }));
}

// ============================================================
// UTIL
// ============================================================
function formatNumber(n) {
  return new Intl.NumberFormat('id-ID').format(Number(n) || 0);
}

function escapeHtml(s) {
  return (s || '').toString()
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function setLoadingMsg(msg) {
  const el = document.getElementById('loadingMsg');
  if (el) el.textContent = msg;
}

function showError(msg) {
  document.getElementById('errorBanner').innerHTML = `<div class="error-banner">${escapeHtml(msg)}</div>`;
}

function formatUpdatedAt(iso) {
  if (!iso) return 'Belum ada data tersinkron';
  const d = new Date(iso);
  return 'Diperbarui ' + d.toLocaleString('id-ID', { dateStyle: 'medium', timeStyle: 'short' });
}

// ============================================================
// THEME TOGGLE (light/dark)
// ============================================================
const THEME_STORAGE_KEY = 'se2026-theme';

function getCurrentTheme() {
  return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
}

function applyThemeUI(theme) {
  const icon = document.getElementById('themeIcon');
  const label = document.getElementById('themeLabel');
  if (theme === 'dark') {
    if (icon) icon.textContent = '☀️';
    if (label) label.textContent = 'Mode Terang';
  } else {
    if (icon) icon.textContent = '🌙';
    if (label) label.textContent = 'Mode Gelap';
  }
}

function toggleTheme() {
  const next = getCurrentTheme() === 'dark' ? 'light' : 'dark';
  if (next === 'dark') {
    document.documentElement.setAttribute('data-theme', 'dark');
  } else {
    document.documentElement.removeAttribute('data-theme');
  }
  try {
    localStorage.setItem(THEME_STORAGE_KEY, next);
  } catch (e) {
    // localStorage tidak tersedia (mis. private browsing ketat) -- abaikan,
    // toggle tetap berfungsi untuk sesi saat ini, hanya tidak tersimpan.
  }
  applyThemeUI(next);

  // Chart.js menggambar warna sebagai nilai statis saat dibuat, sehingga
  // perlu di-render ulang total (bukan cuma update CSS) agar grafik
  // mengikuti palet tema yang baru.
  safeRender(renderChartKecamatan, 'grafik kecamatan');
  safeRender(renderChartStatus, 'grafik status');
}

// ============================================================
// EXPORT (mengikuti filter & pencarian tabel yang aktif)
// Dua format: CSV (ringan, universal) dan XLSX (Excel asli).
// ============================================================
const EXPORT_HEADERS = ['Peran', 'Nama Petugas', 'Email', 'Pengawas', 'Kecamatan', 'Kelurahan', 'Kode SLS', 'Kode Sub SLS', 'Status', 'Jumlah'];
const EXPORT_KEYS = ['role', 'nama_petugas', 'email', 'pengawas_nama', 'nama_kecamatan', 'nama_kelurahan', 'kode_sls', 'kode_subsls', 'status', 'jumlah'];

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

function exportTableToCsv() {
  const rows = getTableRows();
  if (rows.length === 0) {
    alert('Tidak ada data untuk diekspor pada filter saat ini.');
    return;
  }

  const escapeCsvCell = (v) => {
    const s = (v === null || v === undefined) ? '' : String(v);
    if (/[",\n]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
    return s;
  };

  const lines = [EXPORT_HEADERS.join(',')];
  for (const r of rows) {
    lines.push(EXPORT_KEYS.map(k => escapeCsvCell(r[k])).join(','));
  }

  const csvContent = '\uFEFF' + lines.join('\n'); // BOM agar Excel baca UTF-8 dgn benar
  const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8' });
  const tanggal = new Date().toISOString().slice(0, 10);
  downloadBlob(blob, `se2026-monitoring-${tanggal}.csv`);
}

function exportTableToXlsx() {
  const rows = getTableRows();
  if (rows.length === 0) {
    alert('Tidak ada data untuk diekspor pada filter saat ini.');
    return;
  }
  if (typeof XLSX === 'undefined') {
    alert('Pustaka Excel belum termuat. Pastikan koneksi internet stabil, lalu coba lagi.');
    return;
  }

  const sheetData = [EXPORT_HEADERS, ...rows.map(r => EXPORT_KEYS.map(k => r[k] ?? ''))];
  const ws = XLSX.utils.aoa_to_sheet(sheetData);
  ws['!cols'] = [
    { wch: 16 }, // Peran
    { wch: 28 }, // Nama Petugas
    { wch: 30 }, // Email
    { wch: 28 }, // Pengawas
    { wch: 18 }, // Kecamatan
    { wch: 18 }, // Kelurahan
    { wch: 12 }, // Kode SLS
    { wch: 14 }, // Kode Sub SLS
    { wch: 24 }, // Status
    { wch: 10 }, // Jumlah

  ];

  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, 'Tabel Detail');
  const tanggal = new Date().toISOString().slice(0, 10);
  XLSX.writeFile(wb, `se2026-monitoring-${tanggal}.xlsx`);
}

function setupExportDropdown(wrapId, toggleId, menuId, handlers) {
  const wrap = document.getElementById(wrapId);
  const toggleBtn = document.getElementById(toggleId);
  const menu = document.getElementById(menuId);
  if (!wrap || !toggleBtn || !menu) return;

  const closeMenu = () => {
    menu.hidden = true;
    toggleBtn.setAttribute('aria-expanded', 'false');
  };
  const openMenu = () => {
    menu.hidden = false;
    toggleBtn.setAttribute('aria-expanded', 'true');
  };

  toggleBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    if (menu.hidden) openMenu(); else closeMenu();
  });

  menu.querySelectorAll('.export-menu-item').forEach(item => {
    item.addEventListener('click', () => {
      const format = item.dataset.format;
      closeMenu();
      const handler = handlers[format];
      if (handler) handler();
    });
  });

  document.addEventListener('click', (e) => {
    if (!menu.hidden && !wrap.contains(e.target)) closeMenu();
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !menu.hidden) closeMenu();
  });
}

// ============================================================
// EXPORT: Ranking Lengkap Pencacah (mengikuti pencarian yang aktif)
// ============================================================
const RANKING_EXPORT_HEADERS = ['#', 'Nama Petugas', 'Email', 'Pengawas', 'Kecamatan', 'Kelurahan', 'Total Assignment'];

function rankingRowToArray(r) {
  return [r.rank, r.nama, r.email, r.pengawasList.map(p => p.nama).join(', '), r.kecamatan, r.kelurahan, r.total];
}

function exportRankingToCsv() {
  const rows = getFullRankingExportRows();
  if (rows.length === 0) {
    alert('Tidak ada data untuk diekspor pada filter/pencarian saat ini.');
    return;
  }

  const escapeCsvCell = (v) => {
    const s = (v === null || v === undefined) ? '' : String(v);
    if (/[",\n]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
    return s;
  };

  const lines = [RANKING_EXPORT_HEADERS.join(',')];
  for (const r of rows) {
    lines.push(rankingRowToArray(r).map(escapeCsvCell).join(','));
  }

  const csvContent = '\uFEFF' + lines.join('\n');
  const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8' });
  const tanggal = new Date().toISOString().slice(0, 10);
  downloadBlob(blob, `se2026-ranking-pencacah-${tanggal}.csv`);
}

function exportRankingToXlsx() {
  const rows = getFullRankingExportRows();
  if (rows.length === 0) {
    alert('Tidak ada data untuk diekspor pada filter/pencarian saat ini.');
    return;
  }
  if (typeof XLSX === 'undefined') {
    alert('Pustaka Excel belum termuat. Pastikan koneksi internet stabil, lalu coba lagi.');
    return;
  }

  const sheetData = [RANKING_EXPORT_HEADERS, ...rows.map(rankingRowToArray)];
  const ws = XLSX.utils.aoa_to_sheet(sheetData);
  ws['!cols'] = [
    { wch: 6 },  // #
    { wch: 28 }, // Nama Petugas
    { wch: 30 }, // Email
    { wch: 28 }, // Pengawas
    { wch: 18 }, // Kecamatan
    { wch: 18 }, // Kelurahan
    { wch: 16 }, // Total Assignment
  ];

  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, 'Ranking Pencacah');
  const tanggal = new Date().toISOString().slice(0, 10);
  XLSX.writeFile(wb, `se2026-ranking-pencacah-${tanggal}.xlsx`);
}

// ============================================================
// BOOTSTRAP
// ============================================================
async function init() {
  applyThemeUI(getCurrentTheme());
  setupEvents();
  try {
    const json = await loadData();
    document.getElementById('updatedAtText').textContent = formatUpdatedAt(json.updated_at);
    renderKecamatanOptions();
    renderKelurahanOptions();
    renderTableStatusOptions();
    renderAll();
  } catch (err) {
    showError(`Gagal memuat data: ${err.message}`);
    document.getElementById('updatedAtText').textContent = 'Gagal memuat';
    console.error(err);
  } finally {
    document.getElementById('loadingScreen').style.display = 'none';
  }
}

init();