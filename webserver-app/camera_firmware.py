"""The firmware files that can be sent to the feeders over Wi-Fi."""
import hashlib
import os
import re

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "firmware")
ESP32_S3 = 9
MAX_SIZE = 1700 * 1024  # the space for one version on the board


def inspect(data):
    """{'id', 'version', 'built'} of a firmware file. Raises ValueError if it cannot be used.

    The layout is ESP-IDF's: image header (24 bytes), segment header (8), esp_app_desc_t.
    """
    app = data[32:32 + 256]
    if len(app) < 256 or data[0] != 0xE9 or int.from_bytes(app[:4], "little") != 0xABCD5432:
        raise ValueError("This is not a firmware file. Choose build/bird_feeder.bin.")

    def text(start, size):
        return app[start:start + size].split(b"\0")[0].decode("ascii", "replace")

    if text(48, 32) != "bird_feeder" or int.from_bytes(data[12:14], "little") != ESP32_S3:
        raise ValueError("This firmware is for something else. Choose build/bird_feeder.bin.")
    if len(data) > MAX_SIZE:
        raise ValueError("This firmware is too large for the board.")
    if data[23] != 1 or hashlib.sha256(data[:-32]).digest() != data[-32:]:
        raise ValueError("The file is damaged or incomplete.")
    return {"id": app[144:152].hex(), "version": text(16, 32),
            "built": f"{text(96, 16)}, {text(80, 16)[:5]}"}


def path(firmware_id):
    if not re.fullmatch(r"[0-9a-f]{16}", firmware_id or ""):
        return None
    name = os.path.join(FOLDER, f"{firmware_id}.bin")
    return name if os.path.isfile(name) else None


def add(data):
    info = inspect(data)
    os.makedirs(FOLDER, exist_ok=True)
    target = os.path.join(FOLDER, f"{info['id']}.bin")
    with open(target + ".tmp", "wb") as f:
        f.write(data)
    os.replace(target + ".tmp", target)
    return info


def remove(firmware_id):
    name = path(firmware_id)
    if name:
        os.remove(name)


def available():
    """All stored versions, newest upload first."""
    found = []
    for name in os.listdir(FOLDER) if os.path.isdir(FOLDER) else []:
        full = path(name.removesuffix(".bin"))
        if not full:
            continue
        with open(full, "rb") as f:
            try:
                found.append((os.path.getmtime(full), inspect(f.read())))
            except ValueError:
                continue
    return [info for _, info in sorted(found, key=lambda item: item[0], reverse=True)]
