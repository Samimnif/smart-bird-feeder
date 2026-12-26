"""Find birds in a photo and identify their species.

Two models work together:
  1. An object detector finds each bird, so small birds can be cropped.
  2. A classifier trained on iNaturalist photos names the species (964 birds).

Try it on a single photo with: python species_detector.py photo.jpg
"""
import hashlib
import os
import re
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(HERE, "models")
SPECIES_FILE = os.path.join(HERE, "species.txt")

# Increase this when the detection logic changes, so old photos are re-checked.
LOGIC_VERSION = "2"

# Photo results
BIRD = "bird"          # at least one bird was identified
UNSURE = "unsure"      # someone is there, but the species is a guess or unknown
NO_BIRD = "no_bird"

# Detector class numbers (COCO)
COCO_PERSON = 0
COCO_BENCH = 14              # often seen in lawns and window sills
COCO_BIRD = 15
COCO_OTHER_ANIMALS = range(16, 25)  # cat, dog, horse ... giraffe

MIN_BIRD_SCORE = 0.4        # detector: this is a bird
MIN_SPECIES_SCORE = 0.5     # classifier: trust the species name
MIN_GUESS_SCORE = 0.15      # below this, don't even show a guess
MIN_CLOSEUP_SCORE = 0.6     # classifier: stricter when the detector saw no bird
MIN_ANIMAL_SCORE = 0.3
MIN_CLOSEUP_AREA = 0.25     # fraction of the photo
MIN_VISITOR_SCORE = 0.15    # low on purpose: better unsure than a hidden bird
MIN_VISITOR_AREA = 0.06
MIN_SURE_OTHER_SCORE = 0.7
CROP_PADDING = 0.1
MAX_BIRDS = 5


class SpeciesDetector:
    def __init__(self, model_dir=MODEL_DIR, species_file=SPECIES_FILE):
        # Imported here so the web server still runs without it.
        from ai_edge_litert.interpreter import Interpreter

        def load(name):
            path = os.path.join(model_dir, name)
            if not os.path.exists(path):
                raise FileNotFoundError(f"{path} is missing, run: python download_models.py")
            interpreter = Interpreter(path, num_threads=2)
            interpreter.allocate_tensors()
            return interpreter

        self.detector = load("efficientdet_lite1_384_ptq.tflite")
        self.classifier = load("mobilenet_v2_1.0_224_inat_bird_quant.tflite")

        with open(os.path.join(model_dir, "inat_bird_labels.txt"), encoding="utf-8") as f:
            self.labels = [self._parse_label(line) for line in f if line.strip()]
        self.background = self.labels.index(("background", "background"))

        wanted = self._read_species_file(species_file)
        self.allowed = self._allowed_mask(wanted)
        filter_hash = hashlib.sha256("\n".join(sorted(wanted)).encode()).hexdigest()[:8]
        self.version = f"{LOGIC_VERSION}-{filter_hash}"

    @staticmethod
    def _parse_label(line):
        """'Cyanocitta cristata (Blue Jay)' -> ('Cyanocitta cristata', 'Blue Jay')"""
        match = re.fullmatch(r"(.+?) \((.+)\)", line.strip())
        return match.groups() if match else (line.strip(), line.strip())

    @staticmethod
    def _read_species_file(path):
        if not os.path.exists(path):
            return set()
        with open(path, encoding="utf-8-sig") as f:
            lines = (line.strip() for line in f)
            return {line.lower() for line in lines if line and not line.startswith("#")}

    def _allowed_mask(self, wanted):
        if not wanted:
            return np.ones(len(self.labels), dtype=bool)
        known = {name.lower() for label in self.labels for name in label}
        for name in sorted(wanted - known):
            print(f"species.txt: '{name}' is not a bird this model knows, ignoring it")
        if not wanted & known:
            raise ValueError("species.txt contains no birds this model knows")
        mask = np.array([bool({n.lower() for n in label} & wanted) for label in self.labels])
        mask[self.background] = True
        return mask

    def _find_objects(self, image):
        """Return [(class, score, (left, top, right, bottom))] as fractions of the photo."""
        details = self.detector.get_input_details()[0]
        size = int(details["shape"][1])
        scale = size / max(image.size)
        width = max(1, round(image.width * scale))
        height = max(1, round(image.height * scale))
        canvas = Image.new("RGB", (size, size))
        canvas.paste(image.resize((width, height), Image.BILINEAR))
        self.detector.set_tensor(details["index"], np.asarray(canvas, dtype=np.uint8)[None])
        self.detector.invoke()
        boxes, classes, scores = (
            self.detector.get_tensor(d["index"])[0]
            for d in self.detector.get_output_details()[:3])

        objects = []
        for (top, left, bottom, right), cls, score in zip(boxes, classes, scores):
            box = np.clip([left * size / width, top * size / height,
                           right * size / width, bottom * size / height], 0, 1)
            if box[2] > box[0] and box[3] > box[1]:
                objects.append((int(cls), float(score), tuple(float(v) for v in box)))
        return objects

    def _classify(self, image):
        """Return the best allowed label and its score, and whether it is clearly some
        bird, even one missing from species.txt."""
        details = self.classifier.get_input_details()[0]
        size = int(details["shape"][1])
        pixels = np.asarray(image.resize((size, size), Image.BILINEAR), dtype=np.uint8)
        self.classifier.set_tensor(details["index"], pixels[None])
        self.classifier.invoke()
        output = self.classifier.get_output_details()[0]
        scale, zero = output["quantization"]
        scores = (self.classifier.get_tensor(output["index"])[0].astype(float) - zero) * scale
        overall = int(np.argmax(scores))
        is_some_bird = overall != self.background and scores[overall] >= MIN_CLOSEUP_SCORE
        scores[~self.allowed] = -1
        best = int(np.argmax(scores))
        return best, float(scores[best]), is_some_bird

    @staticmethod
    def _square_crop(image, box):
        """Crop a square around the bird; stretching it would hurt identification."""
        left, right = box[0] * image.width, box[2] * image.width
        top, bottom = box[1] * image.height, box[3] * image.height
        half = max(right - left, bottom - top) * (0.5 + CROP_PADDING)
        x, y = (left + right) / 2, (top + bottom) / 2
        return image.crop((
            int(max(0, x - half)), int(max(0, y - half)),
            int(np.ceil(min(image.width, x + half))),
            int(np.ceil(min(image.height, y + half)))))

    def _sighting(self, label, score):
        scientific, common = self.labels[label]
        return {"species": common, "scientific_name": scientific,
                "confidence": round(score, 3)}

    def analyze(self, path):
        """Return (result, sightings) for a photo."""
        with Image.open(path) as f:
            image = f.convert("RGB")

        objects = self._find_objects(image)
        birds = [o for o in objects if o[0] == COCO_BIRD and o[1] >= MIN_BIRD_SCORE]
        if birds:
            sure, guesses = [], []
            for _, _, box in birds[:MAX_BIRDS]:
                label, score, _ = self._classify(self._square_crop(image, box))
                if label == self.background or score < MIN_GUESS_SCORE:
                    continue
                target = sure if score >= MIN_SPECIES_SCORE else guesses
                target.append(self._sighting(label, score))
            if sure:
                return BIRD, sure
            return UNSURE, guesses

        # Birds this close are often cut off or backlit. The detector then takes them for
        # a dog, a person or an object, so use its find but not its name for it.
        label, score, is_some_bird = self._classify(image)
        if not self._has_visitor(objects):
            if not is_some_bird:
                return NO_BIRD, []
            guess = label != self.background and score >= MIN_CLOSEUP_SCORE
            return UNSURE, [self._sighting(label, score)] if guess else []
        if label != self.background and score >= MIN_CLOSEUP_SCORE:
            return BIRD, [self._sighting(label, score)]
        if label == self.background and any(
                (cls == COCO_PERSON or cls in COCO_OTHER_ANIMALS) and s >= MIN_SURE_OTHER_SCORE
                for cls, s, _ in objects):
            return NO_BIRD, []  # clearly a cat, a person ...
        return UNSURE, []

    @staticmethod
    def _has_visitor(objects):
        """Is something large in front of the camera?"""
        for cls, score, (left, top, right, bottom) in objects:
            area = (right - left) * (bottom - top)
            if cls in COCO_OTHER_ANIMALS and score >= MIN_ANIMAL_SCORE and area >= MIN_CLOSEUP_AREA:
                return True
            # Visitors stand in front of the camera, so they reach the bottom edge
            if (cls != COCO_BENCH and score >= MIN_VISITOR_SCORE and bottom >= 0.95
                    and MIN_VISITOR_AREA <= area <= 0.9):
                return True
        return False


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Usage: python species_detector.py photo.jpg [more.jpg ...]")
    detector = SpeciesDetector()
    for photo in sys.argv[1:]:
        result, sightings = detector.analyze(photo)
        names = ", ".join(f"{s['species']} {s['confidence']:.0%}" for s in sightings)
        print(f"{photo}: {result} {names}")
