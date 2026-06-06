import binascii
import logging
import struct
from io import BytesIO

import Padding
from Crypto.Cipher import AES

from .gcode import GCodeFile

log = logging.getLogger(__name__)


class ThreeWFile(object):
    @classmethod
    def from_file(cls, path):
        with open(path, "rb") as f:
            return cls.from_string(f.read())

    @classmethod
    def from_string(cls, string : bytes):
        inst = cls()
        inst.decrypt(string)
        return inst

    def decrypt(self, string : bytes):
        enc_gcode = string[0x2000:]
        aes = AES.new("@xyzprinting.com@xyzprinting.com".encode(), mode=AES.MODE_ECB)
        gcode = aes.decrypt(enc_gcode)
        self.gcode = GCodeFile.from_string(gcode.decode(encoding='utf-8'))

    def encrypt_header(self):
        key = "@xyzprinting.com".encode()
        aes = AES.new(key, mode=AES.MODE_CBC, iv=bytes(16))
        text = self.gcode.header_text
        header = Padding.appendPadding(text)
        return aes.encrypt(header.encode())

    def encrypt(self):
        key = "@xyzprinting.com@xyzprinting.com".encode()
        aes = AES.new(key, mode=AES.MODE_ECB)
        fulltext = self.gcode.text
        padded = Padding.appendPadding(fulltext)
        enc_text = aes.encrypt(padded.encode())

        magic = "3DPFNKG13WTW"
        magic2 = struct.pack("8B", 1, 2, 0, 0, 0, 0, 18, 76)
        blanks = chr(0) * 4684
        tag = "TagEJ256"
        magic3 = struct.pack("4B", 0, 0, 0, 68)
        crc32 = binascii.crc32(enc_text) & 0xFFFFFFFF
        crcstr = struct.pack(">I", crc32)
        encrypted_header = self.encrypt_header()
        bio = BytesIO()
        bio.write(magic.encode())
        bio.write(magic2)
        bio.write(blanks.encode())
        bio.write(tag.encode())
        bio.write(magic3)
        bio.write(crcstr)
        bio.write((chr(0) * (68 - len(crcstr))).encode())
        log.debug("Length of encrypted header: {}".format(len(encrypted_header)))
        if len(encrypted_header) > (8192 - bio.tell()):
            log.error("Header is too big to fit file format!")
        bio.write(encrypted_header)
        left = 8192 - bio.tell()
        bio.write((chr(0) * left).encode())
        bio.write(enc_text)
        return bio.getvalue()

    def __init__(self, gcode=None):
        self.gcode = gcode

    def write(self, path):
        with open(path, "wb") as f:
            f.write(self.encrypt())
