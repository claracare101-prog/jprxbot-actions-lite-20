#!/usr/bin/env python3
"""Unit test handler rumah 20. Semua jaringan di-mock, tanpa token asli.
Jalan: python3 -m unittest test_polling -v"""
import unittest
from unittest import mock

import polling

USER = 6552817781
ENV = {"ALLOWED_USER_ID": str(USER),
       "RUMAH1_WEBHOOK_SECRET": "s1", "RUMAH2_WEBHOOK_SECRET": "s2",
       "RUMAH3_WEBHOOK_SECRET": "s3", "RUMAH4_WEBHOOK_SECRET": "s4"}


def msg(text, user=USER, reply_to=None):
    m = {"message": {"from": {"id": user}, "chat": {"id": 99}, "text": text}}
    if reply_to:
        m["message"]["reply_to_message"] = {"text": reply_to}
    return m


def cb(data, user=USER):
    return {"callback_query": {"id": "cb1", "from": {"id": user},
                               "data": data,
                               "message": {"chat": {"id": 99}}}}


class Harness:
    def __init__(self, webhook_url="", env=None):
        self.sent = []       # (chat_id, text, extra)
        self.photos = []     # (chat_id, bytes, caption)
        self.tg_calls = []   # (method, params)
        self.webhook_url = webhook_url
        self.env = ENV if env is None else env

    def sender(self, chat_id, text, extra=None):
        self.sent.append((chat_id, text, extra))
        return {"ok": True}

    def photo(self, chat_id, img, caption):
        self.photos.append((chat_id, img, caption))
        return {"ok": True}

    def tg(self, method, params):
        self.tg_calls.append((method, params))
        if method == "getWebhookInfo":
            return {"ok": True, "result": {"url": self.webhook_url}}
        return {"ok": True, "result": {}}

    def handle(self, update):
        return polling.handle_update(update, sender=self.sender, tg=self.tg,
                                     photo_sender=self.photo, env=self.env)

    @property
    def texts(self):
        return [t for _c, t, _e in self.sent]


class MenuDanAksesTest(unittest.TestCase):
    def test_menu_tiga_baris(self):
        rows = polling.BUTTONS["inline_keyboard"]
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(len(r) <= 2 for r in rows))
        urls = [b["url"] for r in rows for b in r if "url" in b]
        self.assertEqual(urls, ["https://jprx-games.jprx.workers.dev/"])
        self.assertIn("jprx-games", polling.handle_text("/games"))

    def test_start_kirim_menu_dan_tombol(self):
        h = Harness()
        self.assertIsNone(h.handle(msg("/start")))
        self.assertIn("rumah cadangan 20", h.texts[0])
        self.assertEqual(h.sent[0][2], {"reply_markup": polling.BUTTONS})

    def test_user_lain_ditolak(self):
        h = Harness()
        self.assertFalse(h.handle(msg("/start", user=12345)))
        self.assertFalse(h.handle(cb("rumah", user=12345)))
        self.assertEqual(h.sent, [])

    def test_perintah_ngawur_daftar_perintah(self):
        h = Harness()
        h.handle(msg("/ngawur"))
        self.assertIn("/cuaca", h.texts[0])

    def test_status(self):
        h = Harness()
        h.handle(msg("/status"))
        self.assertIn("cadangan 20", h.texts[0])


class PerintahDataTest(unittest.TestCase):
    def test_cuaca(self):
        geo = {"results": [{"name": "Jakarta", "latitude": -6.2,
                            "longitude": 106.8}]}
        fc = {"current": {"temperature_2m": 31, "relative_humidity_2m": 70},
              "daily": {"temperature_2m_min": [25], "temperature_2m_max": [33],
                        "precipitation_probability_max": [40]}}
        with mock.patch.object(polling, "http_get_json",
                               side_effect=[geo, fc]):
            out = polling.cmd_cuaca("")
        self.assertIn("Jakarta: 31°C", out)
        self.assertIn("40%", out)

    def test_crypto(self):
        data = {c: {"usd": 100, "usd_24h_change": 1.5}
                for c in ("bitcoin", "ethereum", "solana")}
        with mock.patch.object(polling, "http_get_json", return_value=data):
            out = polling.cmd_crypto()
        self.assertIn("BTC: $100 (+1.50%", out)

    def test_kurs_er_api(self):
        data = {"rates": {"IDR": 16000},
                "time_last_update_utc": "Thu, 17 Dec 2026 00:00:01 +0000"}
        with mock.patch.object(polling, "http_get_json", return_value=data):
            self.assertIn("Rp16,000", polling.cmd_kurs())

    def test_kurs_fallback_frankfurter(self):
        data = {"rates": {"IDR": 16100}, "date": "2026-12-17"}
        with mock.patch.object(polling, "http_get_json",
                               side_effect=[Exception("x"), data]):
            self.assertIn("Frankfurter", polling.cmd_kurs())


class ChatDanGambarTest(unittest.TestCase):
    def test_chat_rate_limit_bahasa_indonesia(self):
        with mock.patch.object(polling, "http_get",
                               return_value=(429, "text/plain",
                                             b"Rate limit reached")):
            out = polling.chat_ai("halo")
        self.assertIn("kena batas", out)
        self.assertIn("/gambar", out)

    def test_chat_normal(self):
        with mock.patch.object(polling, "http_get",
                               return_value=(200, "text/plain", b"Halo juga")):
            self.assertIn("Halo juga", polling.chat_ai("halo"))

    def test_gambar_kirim_foto(self):
        h = Harness()
        with mock.patch.object(polling, "http_get",
                               return_value=(200, "image/jpeg", b"\xff\xd8x")):
            h.handle(msg("/gambar kucing oren"))
        self.assertEqual(len(h.photos), 1)
        self.assertIn("kucing oren", h.photos[0][2])

    def test_gambar_kuota_habis_pesan_indonesia(self):
        h = Harness()
        with mock.patch.object(polling, "http_get",
                               return_value=(402, "text/plain", b"")):
            h.handle(msg("/gambar kucing"))
        self.assertEqual(h.photos, [])
        self.assertIn("kena batas kuota", h.texts[-1])

    def test_gambar_tanpa_deskripsi_minta_deskripsi(self):
        h = Harness()
        h.handle(msg("/gambar"))
        self.assertIn("Mau gambar apa", h.texts[0])

    def test_tombol_gambar_force_reply_lalu_deskripsi(self):
        h = Harness()
        h.handle(cb("gambar"))
        self.assertEqual(h.sent[0][2], {"reply_markup": {"force_reply": True}})
        with mock.patch.object(polling, "http_get",
                               return_value=(200, "image/jpeg", b"\xff\xd8x")):
            h.handle(msg("kucing oren", reply_to=h.texts[0]))
        self.assertEqual(len(h.photos), 1)


class GantiRumahTest(unittest.TestCase):
    def test_menu_rumah_lengkap_tanpa_bocor_url_secret(self):
        h = Harness(webhook_url="https://jprxbot-lite-3.netlify.app/webhook/RAHASIA")
        h.handle(cb("rumah"))
        self.assertIn("Cadangan 3 Netlify", h.texts[0])
        self.assertNotIn("RAHASIA", h.texts[0])
        labels = [b["text"] for row in polling.RUMAH_BUTTONS["inline_keyboard"]
                  for b in row]
        for want in ("Kembali ke Rumah Utama", "Cadangan 1", "Cadangan 2",
                     "Cadangan 3", "Cadangan 4", "Status Rumah Aktif"):
            self.assertTrue(any(want in x for x in labels), want)

    def test_kembali_utama_delete_webhook_lalu_exit(self):
        h = Harness()
        h.handle(cb("rumah_utama"))  # minta konfirmasi dulu
        self.assertIn("Yakin pindah", h.texts[0])
        self.assertEqual(h.handle(cb("rumah_ya:rumah_utama")), polling.EXIT)
        self.assertIn(("deleteWebhook", {"drop_pending_updates": False}),
                      h.tg_calls)

    def test_pindah_cadangan_set_webhook_lalu_exit(self):
        for n, base in ((1, "https://jprxbot-lite.jprx.workers.dev"),
                        (2, "https://jprxbot-lite-2.jprx.workers.dev"),
                        (3, "https://jprxbot-lite-3.netlify.app"),
                        (4, "https://jprxbot-lite-4.vercel.app")):
            h = Harness()
            out = h.handle(cb(f"rumah_ya:rumah_cadangan{n}"))
            self.assertEqual(out, polling.EXIT, n)
            method, params = [c for c in h.tg_calls
                              if c[0] == "setWebhook"][0]
            self.assertEqual(params["url"], f"{base}/webhook/s{n}")
            # secret tujuan tidak tampil di chat
            self.assertNotIn(f"/webhook/s{n}", " ".join(h.texts))

    def test_pindah_secret_belum_terpasang_tetap_jalan(self):
        h = Harness(env={"ALLOWED_USER_ID": str(USER)})
        self.assertIsNone(h.handle(cb("rumah_ya:rumah_cadangan2")))
        self.assertIn("belum terpasang", h.texts[0])
        self.assertNotIn("setWebhook", [m for m, _p in h.tg_calls])

    def test_status_rumah(self):
        h = Harness(webhook_url="")
        h.handle(cb("rumah_status"))
        self.assertIn("polling", h.texts[0])


class PreflightDanLoopTest(unittest.TestCase):
    def test_webhook_kosong_boleh_polling(self):
        h = Harness(webhook_url="")
        ok, _ = polling.preflight(h.tg, force=False)
        self.assertTrue(ok)

    def test_webhook_aktif_tanpa_force_jangan_polling(self):
        h = Harness(webhook_url="https://jprxbot-lite.jprx.workers.dev/webhook/RAHASIA")
        ok, pesan = polling.preflight(h.tg, force=False)
        self.assertFalse(ok)
        self.assertIn("Cadangan 1", pesan)
        self.assertNotIn("RAHASIA", pesan)
        self.assertNotIn("deleteWebhook", [m for m, _p in h.tg_calls])

    def test_webhook_aktif_force_ambil_alih(self):
        h = Harness(webhook_url="https://jprxbot-lite-4.vercel.app/webhook/RAHASIA")
        ok, pesan = polling.preflight(h.tg, force=True)
        self.assertTrue(ok)
        self.assertIn("deleteWebhook", [m for m, _p in h.tg_calls])
        self.assertNotIn("RAHASIA", pesan)

    def test_loop_409_exit(self):
        tg = lambda method, params, **kw: {  # noqa: E731
            "ok": False, "error_code": 409, "description": "Conflict"}
        self.assertEqual(polling.poll_loop(tg=tg, max_runtime=60,
                                           sleep=lambda s: None), 1)

    def test_loop_handler_exit_berhenti(self):
        updates = [{"update_id": 7, "message": {}}]
        tg = lambda method, params, **kw: {"ok": True, "result": updates}  # noqa: E731
        self.assertEqual(
            polling.poll_loop(tg=tg, handler=lambda u: polling.EXIT,
                              max_runtime=60, sleep=lambda s: None), 0)

    def test_loop_waktu_habis_berhenti(self):
        jam = iter([0, 0, 100])  # deadline=10, cek kedua lewat
        tg = lambda method, params, **kw: {"ok": True, "result": []}  # noqa: E731
        self.assertEqual(
            polling.poll_loop(tg=tg, handler=lambda u: None, max_runtime=10,
                              now=lambda: next(jam), sleep=lambda s: None), 0)

    def test_tanpa_token_main_gagal_jelas(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(polling.main(), 1)


if __name__ == "__main__":
    unittest.main()
