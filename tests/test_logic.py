"""Testy logiki dat, zmian i anomalii (bez plików i exiftool). Uruchomienie:
.venv\\Scripts\\python -m unittest discover tests"""

import random
import unittest

from fotofix import anomalies, changes, dates, media

H = 3600


def item(id_, rec, name="IMG_0001.JPG", d="Wakacje 2024"):
    it = media.build_item(f"C:/nie-ma/{d}/{name}", rec, "C:/nie-ma", id_)
    it["name"], it["dir"] = name, d
    return it


def fmt(sec):
    return dates.fmt_naive(sec * 1000)


class Dates(unittest.TestCase):
    def test_filename(self):
        f = dates.from_filename("IMG_20230512_143000.jpg")
        self.assertEqual(dates.fmt_naive(f["naive"]), "2023:05:12 14:30:00")
        self.assertTrue(f["withTime"])
        f = dates.from_filename("VID-20230512-WA0001.mp4", dates.naive_ms(2020, 1, 1, 8, 9, 10))
        self.assertEqual(dates.fmt_naive(f["naive"]), "2023:05:12 08:09:10")
        self.assertFalse(f["withTime"])
        self.assertIsNone(dates.from_filename("DSC_0001.JPG"))

    def test_historic_dst(self):
        # w Polsce do 1995 r. czas letni kończył się w ostatnią niedzielę września (Windows tego nie wie)
        if dates.LOCAL_TZ is None or getattr(dates.LOCAL_TZ, "key", "") != "Europe/Warsaw":
            self.skipTest("test dla strefy Europe/Warsaw")
        self.assertEqual(dates.local_offset_string(dates.naive_local_to_epoch(dates.naive_ms(1995, 10, 15, 12))), "+01:00")
        self.assertEqual(dates.local_offset_string(dates.naive_local_to_epoch(dates.naive_ms(1997, 10, 15, 12))), "+02:00")
        # godzina powtórzona przy zmianie czasu → pierwsze wystąpienie (jak JS)
        self.assertEqual(dates.local_offset_string(dates.naive_local_to_epoch(dates.naive_ms(2024, 10, 27, 2, 30))), "+02:00")

    def test_video_set_adds_zone(self):
        it = item(1, {"QuickTime:CreateDate": "2015:06:01 10:00:00"}, "01.mp4")
        ch = {c["tag"]: c["after"] for c in dates.set_changes(it, dates.naive_ms(1998, 7, 19))}
        self.assertIn("Keys:CreationDate", ch)
        self.assertTrue(ch["Keys:CreationDate"].startswith("1998:07:19 00:00:00"))

    def test_shift_keeps_fraction_and_zone(self):
        it = item(1, {"ExifIFD:DateTimeOriginal": "2024:07:12 11:45:00", "XMP-xmp:CreateDate": "2024:07:12 11:45:00.12+02:00"})
        ch = {c["tag"]: c["after"] for c in dates.shift_changes(it, H)}
        self.assertEqual(ch["XMP-xmp:CreateDate"], "2024:07:12 12:45:00.12+02:00")


class Changes(unittest.TestCase):
    def test_rotate_and_readonly(self):
        it = item(1, {"IFD0:Orientation": 6})
        avi = item(2, {"QuickTime:CreateDate": "2015:06:01 10:00:00"}, "film.avi")
        res = changes.build({"type": "rotate", "ids": [1, 2], "addCW": 90}, [it, avi])
        self.assertEqual(res[0]["changes"][0]["after"], "3")
        self.assertEqual(res[1]["changes"], [])

    def test_readonly_gets_file_dates(self):
        mpg = item(1, {"System:FileModifyDate": "2026:10:17 16:00:00+02:00"}, "MOV06524.MPG")
        avi = item(2, {"QuickTime:CreateDate": "2015:06:01 10:00:00"}, "film.avi")
        res = changes.build({"type": "set", "ids": [1, 2], "target": "2007-10-20T15:30:00", "mode": "same"}, [mpg, avi])
        self.assertEqual([c["tag"] for c in res[0]["changes"]], ["System:FileModifyDate", "System:FileCreateDate"])
        self.assertTrue(res[0]["changes"][0]["after"].startswith("2007:10:20 15:30:00"))
        self.assertEqual(res[1]["changes"], [])  # data w metadanych wygrywa z datą pliku — nie udajemy poprawki
        res = changes.build({"type": "gps", "ids": [1], "gps": {"lat": 50, "lon": 19}}, [mpg])
        self.assertEqual(res[0]["changes"], [])

    def test_gps(self):
        it = item(1, {})
        ch = {c["tag"]: c["after"] for c in changes.gps_changes(it, {"lat": -33.9, "lon": 151.2, "alt": 12.34})}
        self.assertEqual((ch["GPS:GPSLatitudeRef"], ch["GPS:GPSAltitude"]), ("S", "12.3"))


class Anomalies(unittest.TestCase):
    def setUp(self):
        random.seed(3)
        base = dates.naive_ms(2023, 8, 5, 9) // 1000
        self.items, t = [], base
        for i in range(40):  # telefon: nieregularnie, przerwy 3–90 min
            t += random.randint(3, 90) * 60
            self.items.append(item(len(self.items) + 1, {"IFD0:Model": "iPhone 12", "ExifIFD:DateTimeOriginal": fmt(t),
                                                          "ExifIFD:OffsetTimeOriginal": "+02:00"}, f"IMG_{1000 + i}.HEIC"))
        self.phone = [it["main"]["local"] // 1000 for it in self.items]

    def test_camera_late_vs_phones(self):
        for i, p in enumerate(random.sample(self.phone, 15)):  # aparat spóźniony o 77 min
            self.items.append(item(len(self.items) + 1, {"IFD0:Make": "Canon", "IFD0:Model": "Canon EOS 600D",
                                                          "ExifIFD:DateTimeOriginal": fmt(p + 90 - 77 * 60)}, f"_MG_{i:04d}.JPG"))
        f = [x for x in anomalies.analyze(self.items, "x") if x["kind"] == "cameraVsPhones"]
        self.assertEqual(len(f), 1)
        self.assertAlmostEqual(f[0]["suggestion"]["seconds"], 77 * 60 - 90, delta=120)

    def test_camera_on_other_days_is_not_flagged(self):
        last = max(self.phone)
        for i in range(15):  # aparat w inne dni, poprawny zegar
            self.items.append(item(len(self.items) + 1, {"IFD0:Model": "E-500",
                                                          "ExifIFD:DateTimeOriginal": fmt(last + 5 * 86400 + i * 420)}, f"P{i:04d}.JPG"))
        self.assertFalse([x for x in anomalies.analyze(self.items, "x") if x["kind"] == "cameraVsPhones"])

    def test_folder_year_and_gps(self):
        vhs = [item(100 + i, {"QuickTime:CreateDate": "2015:06:01 10:00:00"}, f"{i}.mp4", "'97 Kaseta VHS") for i in range(3)]
        gps = [item(200 + i, {"IFD0:Model": "NIKON D90", "ExifIFD:DateTimeOriginal": fmt(1_700_000_000 + i * 600 + 25 * 60 + H),
                              "Composite:GPSDateTime": fmt(1_700_000_000 + i * 600) + "Z"}, f"DSC_{i}.NEF") for i in range(4)]
        f = {x["kind"]: x for x in anomalies.analyze(vhs + gps, "x")}
        self.assertEqual(f["folderYear"]["severity"], "high")
        self.assertEqual(f["gpsClock"]["suggestion"]["seconds"], -25 * 60)
        self.assertEqual(anomalies.year_of("'97 Kaseta VHS"), 1997)


if __name__ == "__main__":
    unittest.main()
