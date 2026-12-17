# @JprxBot rumah cadangan 20 — GitHub Actions (polling darurat)

Rumah terakhir. Bukan webhook: job GitHub Actions yang di-Run manual,
lalu polling `getUpdates` maks ~5,5 jam. Tombol daruratnya adalah
**Run workflow** di GitHub.

Urutan rumah: Utama (VM Muse, polling) → Cadangan 1+2 Cloudflare →
3 Netlify → 4 Vercel → 5 Supabase → … → **20 GitHub Actions (ini)**.
Telegram cuma mengizinkan satu rumah aktif dalam satu waktu (webhook
dan polling saling eksklusif, dua polling = 409 Conflict).

Fitur lite: menu 3 baris (Buat Gambar | Ganti Rumah / Cuaca | Crypto /
Kurs | Bantuan), `/cuaca` (Open-Meteo), `/crypto` (CoinGecko),
`/kurs` (open.er-api, fallback Frankfurter), `/gambar` + chat
Pollinations gratis tanpa key (kena batas = pesan Indonesia + saran
tunggu semenit). Hanya user Telegram 6552817781 yang dilayani.
Tidak ada kunci AI dan tidak ada data kerjaan di sini.

## Kenapa repo publik

Repo privat GitHub Free cuma ~2.000 menit Actions/bulan dan jatah itu
sudah terpakai sebagian buat Santa; satu run darurat rumah ini saja
330 menit, jadi pas benar-benar dibutuhkan job-nya bisa gagal jalan
karena menit habis. Repo publik: menit Actions gratis tanpa batas
untuk runner standar, jadi rumah darurat ini benar-benar bisa jalan.

Yang publik cuma kode lite + URL rumah cadangan 1–4 (webhook-nya
masing-masing dilindungi secret). **Nol secret di repo**: token dan
secret webhook rumah lain hanya hidup di GitHub Actions Secrets,
tidak pernah di kode/log/chat. Workflow hanya `workflow_dispatch`
manual (tanpa schedule/push/pull_request), jadi orang lain/fork tidak
bisa menjalankan job ini dan tidak bisa membaca secrets-nya;
permissions job cuma `contents: read`, concurrency satu run.

## Sekali pasang: isi secrets

Buka https://github.com/claracare101-prog/jprxbot-actions-lite-20/settings/secrets/actions
→ **New repository secret**, isi satu-satu (nilai ditempel Japrax
sendiri, jangan kirim lewat chat):

| Nama secret | Isi |
|---|---|
| `BOT_TOKEN` | Token @JprxBot dari BotFather |
| `RUMAH1_WEBHOOK_SECRET` | Secret webhook Cadangan 1 Cloudflare |
| `RUMAH2_WEBHOOK_SECRET` | Secret webhook Cadangan 2 Cloudflare |
| `RUMAH3_WEBHOOK_SECRET` | Secret webhook Cadangan 3 Netlify |
| `RUMAH4_WEBHOOK_SECRET` | Secret webhook Cadangan 4 Vercel |

`BOT_TOKEN` wajib. Secret rumah 1–4 hanya buat tombol pindah di menu
🏠 Ganti Rumah; yang belum diisi tombolnya menjawab "belum terpasang"
dan rumah 20 tetap jalan.

## Cara darurat (Run workflow)

1. Mesin Jprx mati / bot utama tidak menjawab, dan rumah webhook juga
   bermasalah: buka
   https://github.com/claracare101-prog/jprxbot-actions-lite-20/actions/workflows/rumah-darurat.yml
   → **Run workflow** → **Run workflow** (force biarkan mati).
2. Job cek `getWebhookInfo` dulu. Webhook rumah lain lagi aktif =
   job berhenti dengan pesan log (tidak rebutan) — rumah itu yang
   lagi tugas. Mau ambil alih paksa: Run workflow lagi dengan
   **force** dicentang (webhook lama dimatikan, rumah 20 polling).
3. Kirim `/menu` ke @JprxBot buat cek. Job jalan maks ~5,5 jam
   (timeout workflow 350 menit), lalu berhenti sendiri; Run lagi
   kalau daruratnya masih lanjut.
4. Mesin hidup lagi / mau pindah: di Telegram tekan **🏠 Ganti Rumah**
   → **Kembali ke Rumah Utama** (webhook dimatikan + job ini berhenti,
   bot utama polling lagi) atau **Pindah ke Cadangan 1/2/3/4**
   (webhook rumah tujuan dipasang + job ini berhenti). Ada konfirmasi
   dulu sebelum pindah. Job juga bisa di-Cancel manual dari tab Actions.
5. Kalau bot utama ternyata sudah hidup, `getUpdates` kena 409
   Conflict: job log pesan itu lalu berhenti sendiri, tidak melawan
   bot utama. Run berwarna merah karena 409/webhook aktif itu tanda
   rumah lain yang pegang, bukan kerusakan.

Jangan Run workflow saat bot utama sehat: dua polling rebutan dan
salah satu kena 409.

## Tes

```bash
python3 -m unittest test_polling -v
```

27 tes, semua jaringan di-mock: menu 3 baris, user lain ditolak,
cuaca/crypto/kurs (+fallback), chat + gambar Pollinations kena batas
Bahasa Indonesia, Ganti Rumah (kembali utama = deleteWebhook + exit,
pindah 1–4 = setWebhook + exit, secret belum terpasang tetap jalan,
URL webhook/secret tidak bocor ke chat/log), preflight webhook
aktif/force, loop 409 exit, waktu habis berhenti.
