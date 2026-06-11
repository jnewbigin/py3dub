import os
import shutil
from tempfile import mkdtemp
from unittest import TestCase

from threedub.__main__ import threedub

FilesDir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "files")


class TestMain(TestCase):
    def setUp(self):
        self.tmp = mkdtemp()
        self.root = FilesDir
        self.cwd = os.getcwd()
        os.chdir(self.tmp)

    def tearDown(self):
        # Restore the working directory before removing the temp dir, otherwise
        # later tests run with cwd pointing at a deleted directory.
        os.chdir(self.cwd)
        print("Removing {}".format(self.tmp))
        shutil.rmtree(self.tmp)

    def test_main_encrypt_decrypt(self):
        for name in ["cura", "slic3r", "nohead"]:
            basename = "tube_" + name
            threedub([os.path.join(self.root, basename + ".gcode")])
            self.assertTrue(os.path.exists(basename + ".3w"))
            threedub(["-f", "gcode", basename + ".3w"])
            print(os.listdir("."))
            self.assertTrue(os.path.exists(basename + ".gcode"))
