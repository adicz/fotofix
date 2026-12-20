"""Szybka zmiana dat w nagłówku MP4 i czas GPS z GoPro — na miniaturowych plikach składanych w pamięci."""

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fotofix import changes, dates, mp4  # noqa: E402

atom = mp4._atom


def klv(key, kind, width, data):
    return struct.pack(">4sBBH", key, ord(kind) if kind else 0, width, len(data) // width) + data + b"\0" * (-len(data) % 4)


def gopro_sample(text, fix):
    strm = klv(b"GPSF", "L", 4, struct.pack(">I", fix)) + klv(b"GPSU", "U", 16, text)
    return klv(b"DEVC", "", 1, klv(b"STRM", "", 1, strm))


def make(samples, t=mp4.EPOCH_1904):
    ftyp = atom(b"ftyp", b"mp42" + bytes(4))
    mdat = atom(b"mdat", b"".join(samples))
    off, offs = len(ftyp) + 8, []
    for s in samples:
        offs.append(off)
        off += len(s)
    n = len(samples)

    def full(kind, body):
        return atom(kind, bytes(4) + body)

    stbl = atom(b"stbl", full(b"stsd", struct.pack(">I", 1) + atom(b"gpmd", bytes(8)))
                + full(b"stts", struct.pack(">3I", 1, n, 1000)) + full(b"stsc", struct.pack(">4I", 1, 1, 1, 1))
                + full(b"stsz", struct.pack(f">{n + 2}I", 0, n, *map(len, samples)))
                + full(b"stco", struct.pack(f">{n + 1}I", n, *offs)))
    head = struct.pack(">4I", t, t, 1000, n * 1000)
    trak = atom(b"trak", full(b"tkhd", head + bytes(64))
                + atom(b"mdia", full(b"mdhd", head + bytes(4)) + atom(b"minf", stbl)))
    return ftyp + mdat + atom(b"moov", full(b"mvhd", head + bytes(80)) + trak), len(ftyp + mdat)


class Mp4(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "GH010001.MP4")
        self.data, self.moov = make([gopro_sample(b"160101000000.000", 0), gopro_sample(b"210724072705.000", 3)])
        with open(self.path, "wb") as f:
            f.write(self.data)

    def tearDown(self):
        self.dir.cleanup()

    def read(self):
        with open(self.path, "rb") as f:
            return f.read()

    CH = [{"tag": "QuickTime:CreateDate", "after": "2021:07:24 07:27:04"},
          {"tag": "Track1:MediaModifyDate", "after": "2021:07:24 07:27:04"}]
    ZONE = {"tag": "Keys:CreationDate", "after": "2021:07:24 09:27:04+02:00"}

    def test_gps_start_prefers_fix(self):
        g = mp4.gps_start(self.path)  # druga próbka (1 s od początku) ma pozycję
        self.assertEqual((dates.fmt_naive(g["ts"]), g["fix"]), ("2021:07:24 07:27:04", True))

    def test_same_length_patches_only_dates(self):
        mp4.edit_dates(self.path, self.CH)
        new = self.read()
        self.assertEqual(len(new), len(self.data))
        self.assertEqual(new[:self.moov], self.data[:self.moov])
        self.assertLessEqual(sum(a != b for a, b in zip(new, self.data)), 8)

    def test_zone_appends_header_and_keeps_media(self):
        mp4.edit_dates(self.path, [*self.CH, self.ZONE])
        new = self.read()
        self.assertEqual(new[:self.moov], self.data[:self.moov])
        self.assertEqual(new[self.moov + 4:self.moov + 8], b"free")
        self.assertIn(b"2021-07-24T09:27:04+0200", new)
        mp4.edit_dates(self.path, [{"tag": "Keys:CreationDate", "after": None}])
        with open(self.path, "rb") as f:
            _, moov, _ = mp4._read_moov(f, os.path.getsize(self.path))
        self.assertNotIn(b"creationdate", moov)

    def test_resumes_after_power_loss_with_two_headers(self):
        mp4.edit_dates(self.path, [*self.CH, self.ZONE])
        with open(self.path, "r+b") as f:
            f.seek(self.moov + 4)
            f.write(b"moov")  # zanik zasilania przed oznaczeniem starego nagłówka
        mp4.edit_dates(self.path, [{**self.ZONE, "after": "2021:07:24 10:00:00+02:00"}])
        new = self.read()
        self.assertEqual(new[self.moov + 4:self.moov + 8], b"free")
        self.assertIn(b"2021-07-24T10:00:00+0200", new)

    def test_damaged_file_is_left_alone(self):
        with open(self.path, "wb") as f:
            f.write(self.data[:-20])
        with self.assertRaises(mp4.Mp4Error):
            mp4.edit_dates(self.path, self.CH)
        self.assertEqual(self.read(), self.data[:-20])

    def test_only_dates_can_be_fast(self):
        self.assertTrue(mp4.can_edit("mp4", self.CH))
        self.assertFalse(mp4.can_edit("jpg", self.CH))
        self.assertFalse(mp4.can_edit("mp4", [*self.CH, {"tag": "Rotation", "after": "90"}]))


class GpsTime(unittest.TestCase):
    def photo(self, id_, name, local, gps=None):
        return {"id": id_, "name": name, "path": f"C:/x/{name}", "kind": "image", "ext": name[-3:].lower(), "writable": True,
                "main": {"local": local, "ts": local, "fromFile": False, "tag": "ExifIFD:DateTimeOriginal"}, "gpsUtc": gps,
                "dates": {"ExifIFD:DateTimeOriginal": dates.fmt_naive(local)}, "offsets": {}}

    def test_raw_takes_time_from_its_jpg(self):
        clock, gps = dates.naive_ms(2016, 7, 4, 5, 31, 11), dates.naive_ms(2021, 7, 24, 7, 26, 29)
        jpg, gpr = self.photo(1, "G1.JPG", clock, gps), self.photo(2, "G1.GPR", clock)
        other = self.photo(3, "G2.GPR", clock)
        res = changes.build({"type": "gpsTime", "ids": [1, 2, 3]}, [jpg, gpr, other])
        want = dates.fmt_naive(dates.epoch_to_naive_local(gps))
        self.assertEqual([r["changes"][0]["after"] for r in res[:2]], [want, want])
        self.assertEqual(res[2]["changes"], [])


if __name__ == "__main__":
    unittest.main()
