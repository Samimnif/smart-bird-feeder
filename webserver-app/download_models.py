"""Download the bird detection models into models/ (about 10 MB, run once).

The models come from Google Coral's test_data repository (Apache 2.0).
"""
import hashlib
import os
import urllib.request

from species_detector import MODEL_DIR

BASE_URL = ("https://raw.githubusercontent.com/google-coral/test_data/"
            "104342d2d3480b3e66203073dac24f4e2dbb4c41/")
FILES = {
    "efficientdet_lite1_384_ptq.tflite":
        "e60015fa3c7ae3c3d7f4eb438f8e975b575536cbc09d14755ef3e80da809e866",
    "mobilenet_v2_1.0_224_inat_bird_quant.tflite":
        "350fcd8cf1df1560060d464595dfed8b174b05792788052896004848d9ad04f9",
    "inat_bird_labels.txt":
        "a16108dfe3f8daff015b87a97ab6a17e717b9b1bccd719f6d8f747746d7b9277",
}


def main():
    os.makedirs(MODEL_DIR, exist_ok=True)
    for name, expected in FILES.items():
        path = os.path.join(MODEL_DIR, name)
        if os.path.exists(path):
            with open(path, "rb") as f:
                if hashlib.sha256(f.read()).hexdigest() == expected:
                    print(f"{name}: already downloaded")
                    continue
        print(f"{name}: downloading...")
        with urllib.request.urlopen(BASE_URL + name, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise SystemExit(f"{name}: checksum mismatch, file not saved")
        with open(path, "wb") as f:
            f.write(data)
    print(f"Models ready in {MODEL_DIR}")


if __name__ == "__main__":
    main()
