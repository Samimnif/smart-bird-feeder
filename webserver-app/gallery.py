"""Photo list, filters, undoable delete and statistics for the web pages."""
import datetime
import os
import re
import time
from collections import Counter, defaultdict

PHOTO_EXTENSIONS = (".jpeg", ".jpg", ".png")
TRASH_SECONDS = 24 * 60 * 60

# Value of the "show" filter -> (name on the page, photo states it includes)
SHOW_FILTERS = {
    "favourites": ("Favourites", None),
    "birds": ("Identified birds", ("bird",)),
    "unsure": ("Unsure", ("unsure",)),
    "no_bird": ("No bird", ("no_bird",)),
    "other": ("Not checked or unreadable", ("pending", "error")),
}

# Value of the "range" filter -> (name on the page, days; None = everything)
RANGES = {
    "1": ("Last 24 hours", 1),
    "7": ("Last 7 days", 7),
    "30": ("Last 30 days", 30),
    "all": ("All time", None),
}


def photo_time(folder, name):
    """Unix time of a photo. The name is used first, as copying changes the file's date."""
    match = re.match(r"image_(\d{8}_\d{6})_", name)
    if match:
        try:
            return datetime.datetime.strptime(match[1], "%Y%m%d_%H%M%S").timestamp()
        except ValueError:
            pass
    return os.path.getmtime(os.path.join(folder, name))


def list_photos(folder, results, favourites=frozenset(), feeders=None):
    """All photos, newest first, together with what was found in them."""
    photos = []
    for name in os.listdir(folder):
        if not name.lower().endswith(PHOTO_EXTENSIONS):
            continue
        try:
            taken = photo_time(folder, name)
        except FileNotFoundError:
            continue
        found = results.get(name, {"result": "pending", "sightings": []})
        photos.append({
            "name": name,
            "epoch": taken,
            "time": datetime.datetime.fromtimestamp(taken),
            "result": found["result"],
            "sightings": found["sightings"],
            "confirmed": found.get("confirmed", False),
            "favourite": name in favourites,
            "feeder": (feeders or {}).get(name, 1),
        })
    photos.sort(key=lambda p: (p["epoch"], p["name"]), reverse=True)
    return photos


def filter_photos(photos, species="", show=""):
    if species:
        photos = [p for p in photos if p["result"] == "bird"
                  and any(s["species"] == species for s in p["sightings"])]
    if show == "favourites":
        photos = [p for p in photos if p["favourite"]]
    elif show in SHOW_FILTERS:
        states = SHOW_FILTERS[show][1]
        photos = [p for p in photos if p["result"] in states]
    return photos


def is_photo_name(name):
    return name == os.path.basename(name) and name.lower().endswith(PHOTO_EXTENSIONS)


def trash_photos(folder, names):
    """Move photos to the trash, where they can be restored for a day. Returns those moved."""
    trash = os.path.join(folder, "trash")
    os.makedirs(trash, exist_ok=True)
    moved = []
    for name in names:
        try:
            os.replace(os.path.join(folder, name),
                       os.path.join(trash, f"{int(time.time())}_{name}"))
            moved.append(name)
        except OSError as e:
            print(f"Could not delete {name}: {e}")
    return moved


def restore_photos(folder, names):
    """Bring photos back from the trash. Returns those restored."""
    trash = os.path.join(folder, "trash")
    entries = sorted(os.listdir(trash)) if os.path.isdir(trash) else []
    newest = {entry.partition("_")[2]: entry for entry in entries}
    restored = []
    for name in names:
        target = os.path.join(folder, name)
        if name not in newest or os.path.exists(target):
            continue
        try:
            os.replace(os.path.join(trash, newest[name]), target)
            restored.append(name)
        except OSError as e:
            print(f"Could not restore {name}: {e}")
    return restored


def empty_trash(folder):
    """Remove photos deleted over a day ago. Returns the names that are gone for good."""
    trash = os.path.join(folder, "trash")
    gone = []
    for entry in os.listdir(trash) if os.path.isdir(trash) else []:
        deleted_at, _, name = entry.partition("_")
        if deleted_at.isdigit() and time.time() - int(deleted_at) > TRASH_SECONDS:
            os.remove(os.path.join(trash, entry))
            if not os.path.exists(os.path.join(folder, name)):
                gone.append(name)
    return gone


def species_in(photo):
    """Identified species in a photo, each counted once."""
    if photo["result"] != "bird":
        return set()
    return {s["species"] for s in photo["sightings"]}


def best_first(photos, species):
    """Photos of a species: favourites first, then the clearest matches, then the newest."""
    def rank(photo):
        match = max(s["confidence"] for s in photo["sightings"] if s["species"] == species)
        return photo["favourite"], match, photo["epoch"]
    return sorted(photos, key=rank, reverse=True)


def life_list(photos):
    """Every identified species with photo count, first and last visit."""
    birds = {}
    for photo in photos:
        for sighting in photo["sightings"] if photo["result"] == "bird" else []:
            bird = birds.setdefault(sighting["species"], {
                "species": sighting["species"],
                "scientific_name": sighting["scientific_name"],
                "names": set(), "first": photo["time"], "last": photo["time"],
                "best": photo["name"], "rank": (False, 0)})
            bird["names"].add(photo["name"])
            bird["first"] = min(bird["first"], photo["time"])
            bird["last"] = max(bird["last"], photo["time"])
            rank = (photo["favourite"], sighting["confidence"])
            if rank > bird["rank"]:
                bird["best"], bird["rank"] = photo["name"], rank
    for bird in birds.values():
        bird["photos"] = len(bird.pop("names"))
    return sorted(birds.values(), key=lambda b: (-b["photos"], b["species"]))


def _day(date):
    return f"{date:%b} {date.day}"


def _timeline(photos, days, now):
    """Photo counts over time, in hours, days, weeks or months depending on the span."""
    counts = Counter()
    if days == 1:
        hour = now.replace(minute=0, second=0, microsecond=0)
        slots = [hour - datetime.timedelta(hours=h) for h in range(23, -1, -1)]
        for p in photos:
            counts[p["time"].replace(minute=0, second=0, microsecond=0)] += 1
        return "hour", [[f"{s:%H}:00", counts[s]] for s in slots]

    today = now.date()
    first = min((p["time"].date() for p in photos), default=today)
    if days:
        first = today - datetime.timedelta(days=days - 1)
    span = (today - first).days + 1
    if span <= 31:
        slots = [first + datetime.timedelta(days=d) for d in range(span)]
        for p in photos:
            counts[p["time"].date()] += 1
        return "day", [[_day(s), counts[s]] for s in slots]
    if span <= 182:
        def week(date):
            return date - datetime.timedelta(days=date.weekday())
        for p in photos:
            counts[week(p["time"].date())] += 1
        slots = [week(first) + datetime.timedelta(weeks=w)
                 for w in range((week(today) - week(first)).days // 7 + 1)]
        return "week", [[f"Week of {_day(s)}", counts[s]] for s in slots]
    for p in photos:
        counts[(p["time"].year, p["time"].month)] += 1
    months = range(first.year * 12 + first.month - 1, today.year * 12 + today.month)
    slots = [datetime.date(m // 12, m % 12 + 1, 1) for m in months]
    return "month", [[f"{s:%b %Y}", counts[(s.year, s.month)]] for s in slots]


def build_stats(all_photos, days, now=None):
    now = now or datetime.datetime.now()
    photos = all_photos
    if days == 1:
        start = now.replace(minute=0, second=0, microsecond=0) - datetime.timedelta(hours=23)
        photos = [p for p in all_photos if p["time"] >= start]
    elif days:
        start = now.date() - datetime.timedelta(days=days - 1)
        photos = [p for p in all_photos if p["time"].date() >= start]

    visits = [p for p in photos if p["result"] in ("bird", "unsure")]
    checked = [p for p in photos if p["result"] in ("bird", "unsure", "no_bird")]
    birds = life_list(photos)

    hours = Counter(p["time"].hour for p in visits)
    weekdays = Counter(p["time"].weekday() for p in visits)
    by_species = defaultdict(Counter)
    for p in visits:
        for name in species_in(p):
            by_species[name][p["time"].hour] += 1

    unit, timeline = _timeline(visits, days, now)
    peak = max(range(24), key=lambda h: hours[h]) if visits else None
    names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    first_ever = {b["species"]: b["first"] for b in life_list(all_photos)}
    new_species = [b["species"] for b in birds if b["first"] == first_ever[b["species"]]]
    return {
        "photos": len(photos),
        "visits": len(visits),
        "birds": birds,
        "new_species": new_species if days else [],
        "peak": f"{peak:02d}:00\u2013{(peak + 1) % 24:02d}:00" if visits else None,
        "checked": len(checked),
        "false_triggers": len(checked) - len(visits),
        "unit": unit,
        "charts": {
            "timeline": timeline,
            "hours": [[f"{h:02d}:00", hours[h]] for h in range(24)],
            "weekdays": [[name, weekdays[i]] for i, name in enumerate(names)],
            "species": [[b["species"], b["photos"]] for b in birds[:10]],
            "heatmap": [[b["species"], [by_species[b["species"]][h] for h in range(24)]]
                        for b in birds[:8]],
        },
    }
