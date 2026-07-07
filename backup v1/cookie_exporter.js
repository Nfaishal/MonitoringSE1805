/**
 * cookie_exporter.js
 * ================================================================
 * Jalankan script ini di Console browser (F12 → Console) setelah
 * login ke FASIH-SM, untuk mengexport cookie session ke file JSON
 * yang akan dipakai oleh backend Python.
 *
 * Cara pakai:
 *   1. Buka Chrome, pastikan VPN ForticClient aktif
 *   2. Buka https://fasih-sm.bps.go.id dan login manual (seperti biasa)
 *   3. Setelah berhasil masuk ke halaman utama FASIH-SM, tekan F12
 *   4. Buka tab "Console"
 *   5. Copy-paste SELURUH isi file ini ke Console, lalu tekan Enter
 *   6. File "fasih_cookies.json" akan otomatis terunduh
 *   7. Pindahkan file tersebut ke folder "backend/" di proyek kamu
 *
 * Kapan perlu export ulang?
 *   - Cookie biasanya berlaku ~8 jam atau sampai browser ditutup
 *   - Kalau backend melaporkan error "Cookie expired" atau "401/403",
 *     berarti perlu login ulang dan export cookie lagi
 *   - Tidak perlu export ulang setiap kali extract data -- hanya
 *     saat cookie sudah kadaluarsa
 */

(function exportFasihCookies() {
  // Kumpulkan semua cookie yang tersedia di domain ini
  const cookieString = document.cookie;
  if (!cookieString) {
    alert('Tidak ada cookie yang ditemukan. Pastikan kamu sudah login ke FASIH-SM terlebih dahulu.');
    return;
  }

  // Parse cookie string menjadi array of {name, value}
  const cookies = cookieString.split(';').map(pair => {
    const idx = pair.indexOf('=');
    const name = pair.slice(0, idx).trim();
    const value = pair.slice(idx + 1).trim();
    return {
      name,
      value,
      domain: location.hostname,
      path: '/',
    };
  }).filter(c => c.name); // buang yang kosong

  // Cek apakah XSRF-TOKEN ada (wajib untuk request API)
  const hasXsrf = cookies.some(c => c.name === 'XSRF-TOKEN');
  if (!hasXsrf) {
    alert(
      'PERINGATAN: Cookie XSRF-TOKEN tidak ditemukan!\n\n' +
      'Ini biasanya berarti kamu belum benar-benar masuk ke halaman FASIH-SM ' +
      '(baru sampai halaman login SSO saja).\n\n' +
      'Pastikan kamu sudah login dan berada di halaman utama FASIH-SM ' +
      'sebelum menjalankan script ini.'
    );
    return;
  }

  console.log(`Ditemukan ${cookies.length} cookie:`);
  cookies.forEach(c => console.log(`  ${c.name} = ${c.value.slice(0, 40)}${c.value.length > 40 ? '...' : ''}`));

  // Download sebagai file JSON
  const json = JSON.stringify(cookies, null, 2);
  const blob = new Blob([json], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'fasih_cookies.json';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);

  console.log('%c✓ Cookie berhasil diexport ke fasih_cookies.json', 'color: green; font-weight: bold');
  console.log('Pindahkan file tersebut ke folder backend/ di proyek SE2026 Monitor.');
})();
