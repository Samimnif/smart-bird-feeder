"""The firmware file offered to the camera for updates over Wi-Fi."""
import os
import time

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "firmware")
FILE = os.path.join(FOLDER, "bird_feeder.bin")

ESP32_S3 = 9
SETTLE_SECONDS = 10


def read_firmware(path=FILE):
    """{'id', 'version', 'built'} of the file, or None if there is nothing to offer.

    The layout is ESP-IDF's: image header (24 bytes), segment header (8), esp_app_desc_t.
    """
    try:
        if time.time() - os.path.getmtime(path) < SETTLE_SECONDS:
            return None  # may still be copying
        with open(path, "rb") as f:
            data = f.read(32 + 176)
    except OSError:
        return None
    if len(data) < 32 + 176 or data[0] != 0xE9 or int.from_bytes(data[12:14], "little") != ESP32_S3:
        return None
    app = data[32:]

    def text(start, size):
        return app[start:start + size].split(b"\0")[0].decode("ascii", "replace")

    if int.from_bytes(app[:4], "little") != 0xABCD5432 or text(48, 32) != "bird_feeder":
        return None
    return {"id": app[144:152].hex(), "version": text(16, 32),
            "built": f"{text(96, 16)} {text(80, 16)[:5]}"}
