import hashlib
import ssl
import tempfile
import threading
import time
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from skyvoice import files
from skyvoice.files import RemoteFile, fetch

CONTENT = {"a.bin": b"a" * 3_000_000, "b.bin": b"b" * 1_000_000, "slow.bin": b"c" * 8000}


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def copyfile(self, source, outputfile):
        if "slow" not in self.path:
            return super().copyfile(source, outputfile)
        while block := source.read(2000):
            outputfile.write(block)
            time.sleep(0.12)


class Downloads(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source, self.target = Path(folder.name, "source"), Path(folder.name, "target")
        source.mkdir()
        for name, content in CONTENT.items():
            (source / name).write_bytes(content)
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=source))
        server.daemon_threads = False  # so that closing it waits until it has let go of the files
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.address = f"http://127.0.0.1:{server.server_port}/"
        self.reports = []
        files.on_progress(lambda *report: self.reports.append(report))
        self.addCleanup(files._listeners.clear)

    def file(self, name, content=None):
        content = content or CONTENT[name]
        return RemoteFile(self.address + name, self.target / name, len(content), hashlib.sha256(content).hexdigest())

    def test_several_files_are_one_download(self):
        fetch("both", [self.file("a.bin"), self.file("b.bin")])
        self.assertEqual((self.target / "a.bin").read_bytes(), CONTENT["a.bin"])
        done = [report[1] for report in self.reports]
        self.assertEqual(done, sorted(done))
        self.assertEqual(self.reports[-1], ("both", 4_000_000, 4_000_000))

    def test_a_slow_download_shows_that_it_goes_on(self):
        fetch("slow", [self.file("slow.bin")])
        self.assertGreater(len(self.reports), 2)
        self.assertEqual(self.reports[-1], ("slow", 8000, 8000))

    def test_only_missing_files_count(self):
        fetch("first", [self.file("a.bin")])
        self.reports.clear()
        fetch("both", [self.file("a.bin"), self.file("b.bin")])
        self.assertEqual(self.reports[-1], ("both", 1_000_000, 1_000_000))
        self.assertEqual({total for _, _, total in self.reports}, {1_000_000})
        self.reports.clear()
        fetch("both", [self.file("a.bin"), self.file("b.bin")])
        self.assertEqual(self.reports, [])

    def test_a_damaged_file_is_not_kept(self):
        with self.assertRaises(RuntimeError):
            fetch("damaged", [self.file("a.bin", b"something else")])
        self.assertEqual(list(self.target.iterdir()), [])
        self.assertEqual(self.reports[-1], ("damaged", 0, 0))

    def test_a_new_windows_without_certificates_can_download(self):
        with mock.patch.object(ssl.SSLContext, "load_default_certs"):
            self.assertGreater(files._certificates().cert_store_stats()["x509_ca"], 100)


if __name__ == "__main__":
    unittest.main()
