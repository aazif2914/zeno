import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

from zeno.connect.download import ApkShare


class DownloadTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        apk = Path(directory.name) / "sample.apk"
        apk.write_bytes(b"android test")
        self.share = ApkShare(apk)
        self.addCleanup(self.share.stop)
        self.enterContext(patch("zeno.connect.discovery.lan_addresses", return_value=["127.0.0.1"]))

    def test_scope(self):
        with self.assertRaises(ValueError):
            self.share.start("0.0.0.0")
        data = self.share.start("127.0.0.1")
        with urlopen(data["url"], timeout=2) as response:
            self.assertEqual(response.read(), b"android test")
        for bad in (data["url"] + "?query", data["url"].split("/")[0] + "//" + data["url"].split("/")[2] + "/"):
            with self.assertRaises(HTTPError) as error:
                urlopen(bad, timeout=2)
            self.assertEqual(error.exception.code, 404)

    def test_expiry_and_regeneration(self):
        original = self.share.start("127.0.0.1")
        current = self.share.start("127.0.0.1", ttl=0.25)
        self.assertNotEqual(original["url"], current["url"])
        with self.assertRaises(OSError):
            urlopen(original["url"], timeout=2)
        time.sleep(0.5)
        self.assertIsNone(self.share.server)
