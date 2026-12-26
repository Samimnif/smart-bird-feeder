"""Identify birds in the background, so uploads never wait for the models."""
import datetime
import os
import threading
import traceback

from gallery import photo_time

PHOTO_EXTENSIONS = (".jpeg", ".jpg", ".png")
RESCAN_SECONDS = 60


class DetectionWorker:
    """Checks every photo in the folder that has no result yet, newest first."""

    def __init__(self, folder, db, detector_factory):
        self.folder = folder
        self.db = db
        self.detector_factory = detector_factory
        self._wake = threading.Event()

    def start(self):
        threading.Thread(target=self._run, name="bird-detection", daemon=True).start()

    def wake(self):
        self._wake.set()

    def _run(self):
        try:
            detector = self.detector_factory()
        except Exception as e:
            print(f"Bird detection is off: {e}", flush=True)
            return
        print("Bird detection is running", flush=True)
        while True:
            self._wake.clear()
            try:
                self.process_pending(detector)
            except Exception:
                traceback.print_exc()
            self._wake.wait(RESCAN_SECONDS)

    def process_pending(self, detector):
        while True:
            done = self.db.analyzed_filenames(detector.version)
            pending = []
            for name in os.listdir(self.folder):
                if name.lower().endswith(PHOTO_EXTENSIONS) and name not in done:
                    try:
                        taken = photo_time(self.folder, name)
                    except FileNotFoundError:
                        continue
                    pending.append((taken, name))
            if not pending:
                return
            # One photo at a time, so a new upload goes ahead of a long backlog.
            self._process(detector, *max(pending))

    def _process(self, detector, taken, name):
        path = os.path.join(self.folder, name)
        try:
            result, sightings = detector.analyze(path)
        except FileNotFoundError:
            return  # deleted in the meantime
        except Exception as e:
            print(f"Could not analyze {name}: {e}", flush=True)
            result, sightings = "error", []
        captured_at = datetime.datetime.fromtimestamp(taken).strftime("%Y-%m-%d %H:%M:%S")
        self.db.save_result(name, captured_at, result, detector.version, sightings)
        if not os.path.exists(path):
            self.db.delete_result(name)
