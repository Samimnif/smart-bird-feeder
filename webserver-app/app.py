import functools
import os
import re
from flask import Flask, abort, render_template, request, redirect, send_file, url_for, flash, jsonify
from werkzeug.utils import secure_filename
import base64
import datetime
import uuid
from sql_database import *
from detection_worker import DetectionWorker
import battery
import camera_firmware
import gallery

app = Flask(__name__)

UPLOAD_FOLDER = 'static/uploads'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16 MB limit

db = VoltageDB()
detections = DetectionDB()


def load_detector():
    from species_detector import SpeciesDetector
    return SpeciesDetector()


worker = DetectionWorker(UPLOAD_FOLDER, detections, load_detector)

# Allowed image extensions
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def get_photos():
    return gallery.list_photos(UPLOAD_FOLDER, detections.get_results(), detections.get_favourites())


def current_filters():
    """The active filters, ready to be passed on in links."""
    filters = {'species': request.args.get('species', ''), 'show': request.args.get('show', '')}
    return {key: value for key, value in filters.items() if value}


@functools.lru_cache(maxsize=1)
def read_species_names():
    """Every bird the model knows: common name -> scientific name."""
    from species_detector import MODEL_DIR, SpeciesDetector
    with open(os.path.join(MODEL_DIR, 'inat_bird_labels.txt'), encoding='utf-8') as f:
        names = dict(reversed(SpeciesDetector._parse_label(line)) for line in f if line.strip())
    names.pop('background', None)
    return dict(sorted(names.items()))


def species_names():
    try:
        return read_species_names()
    except (ImportError, FileNotFoundError):
        return {}  # models not installed


@app.route('/')
def main_page():
    photos = get_photos()
    today = datetime.date.today()
    todays = [p for p in photos if p['time'].date() == today and p['result'] in ('bird', 'unsure')]
    return render_template(
        'main.html',
        title="Main",
        latest=photos[0] if photos else None,
        recent=photos[1:9],
        todays=todays,
        todays_species=sorted(set().union(*map(gallery.species_in, todays))),
        species_total=len(gallery.life_list(photos)),
        battery=battery.describe(db.get_latest()))


@app.route('/stats')
def stats_page():
    selected = request.args.get('range', '7')
    if selected not in gallery.RANGES:
        selected = '7'
    days = gallery.RANGES[selected][1]
    stats = gallery.build_stats(get_photos(), days)
    stats['charts']['battery'] = db.get_history(days)
    return render_template('stats.html', title="Stats", stats=stats, ranges=gallery.RANGES,
                           selected=selected, battery=battery.describe(db.get_latest()),
                           firmware=camera_firmware.read_firmware(),
                           running=db.get_camera_firmware())


@app.route('/upload_voltage', methods=['POST'])
def upload_voltage():
    try:
        data = request.get_json()
        voltage = float(data.get("voltage"))

        if not isinstance(voltage, float):
            return jsonify({"error": "Invalid voltage value"}), 400

        db.insert_voltage(voltage)

        return jsonify({"message": "Voltage saved"}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/history')
def history():
    per_page = 48
    filters = current_filters()
    everything = get_photos()
    photos = gallery.filter_photos(everything, **filters)
    total_pages = max(1, -(-len(photos) // per_page))  # round up
    page = min(max(1, request.args.get('page', 1, type=int)), total_pages)
    start = (page - 1) * per_page
    # First, last and the pages around the current one
    page_links = sorted({1, total_pages, *range(max(1, page - 2), min(total_pages, page + 2) + 1)})
    return render_template(
        'history.html', title="History",
        photos=photos[start:start + per_page], count=len(photos),
        deletable=sum(not p['favourite'] for p in photos),
        page=page, total_pages=total_pages, page_links=page_links, filters=filters,
        species_list=sorted(b['species'] for b in gallery.life_list(everything)),
        show_filters=gallery.SHOW_FILTERS)


@app.route('/birds')
def birds_page():
    return render_template('birds.html', title="Birds", birds=gallery.life_list(get_photos()))


@app.route('/birds/<species>')
def species_page(species):
    photos = gallery.filter_photos(get_photos(), species=species)
    if not photos:
        abort(404)
    return render_template(
        'species.html', title=species,
        bird=next(b for b in gallery.life_list(photos) if b['species'] == species),
        photos=gallery.best_first(photos, species)[:9],
        days_seen=len({p['time'].date() for p in photos}),
        stats=gallery.build_stats(photos, None))


@app.route('/photo/<filename>')
def photo_page(filename):
    filters = current_filters()
    everything = get_photos()
    photos = gallery.filter_photos(everything, **filters)
    index = next((i for i, p in enumerate(photos) if p['name'] == filename), None)
    if index is None:
        if any(p['name'] == filename for p in everything):  # no longer matches the filter
            return redirect(url_for('photo_page', filename=filename))
        abort(404)
    return render_template(
        'photo.html', title="Photo", photo=photos[index],
        newer=photos[index - 1] if index > 0 else None,
        older=photos[index + 1] if index + 1 < len(photos) else None,
        position=index + 1, count=len(photos), filters=filters,
        species_names=species_names(),
        regulars=[b['species'] for b in gallery.life_list(everything)[:6]],
        problem=request.args.get('problem'))


@app.route('/identify/<filename>', methods=['POST'])
def identify(filename):
    """Save what a person says is in the photo."""
    filters = current_filters()
    before = [p['name'] for p in gallery.filter_photos(get_photos(), **filters)]
    if filename not in before:
        abort(404)

    action = request.form.get('action')
    if action == 'reset':
        detections.delete_correction(filename)
    elif action == 'no_bird':
        detections.save_correction(filename, '', '')
    else:
        typed = (request.form.get('regular') or request.form.get('species', '')).strip()
        names = {name.lower(): name for name in species_names()}
        if typed.lower() not in names:
            return redirect(url_for('photo_page', filename=filename, problem=typed or ' ', **filters))
        species = names[typed.lower()]
        detections.save_correction(filename, species, species_names()[species])

    # If the photo no longer matches the filter, continue with the next one
    after = {p['name'] for p in gallery.filter_photos(get_photos(), **filters)}
    index = before.index(filename)
    for name in [filename, *before[index + 1:], *reversed(before[:index])]:
        if name in after:
            return redirect(url_for('photo_page', filename=name, **filters))
    return redirect(url_for('history'))


@app.errorhandler(404)
def not_found(error):
    return render_template('404.html', title="Not found"), 404


def empty_trash():
    """Forget photos that can no longer be restored, together with their results."""
    gone = gallery.empty_trash(UPLOAD_FOLDER)
    if gone:
        detections.delete_results(gone)


def requested_photos():
    data = request.get_json(silent=True)
    names = data.get('names') if isinstance(data, dict) else None
    if (not isinstance(names, list) or not names
            or not all(isinstance(n, str) and gallery.is_photo_name(n) for n in names)):
        abort(400)
    return names


@app.route('/photo-names')
def photo_names():
    """Names of all photos matching the filters, for "select all". Favourites are protected."""
    photos = gallery.filter_photos(get_photos(), **current_filters())
    return jsonify([p['name'] for p in photos if not p['favourite']])


@app.route('/favourite', methods=['POST'])
def set_favourite():
    name = requested_photos()[0]
    if not os.path.exists(os.path.join(UPLOAD_FOLDER, name)):
        abort(404)
    detections.set_favourite(name, request.get_json().get('on') is True)
    return jsonify({'done': [name]})


@app.route('/delete', methods=['POST'])
def delete_photos():
    names = requested_photos()
    if len(names) > 1:  # favourites can only be deleted one at a time
        favourites = detections.get_favourites()
        names = [name for name in names if name not in favourites]
    empty_trash()
    # Results are kept while the photos can still be restored
    return jsonify({'done': gallery.trash_photos(UPLOAD_FOLDER, names)})


@app.route('/restore', methods=['POST'])
def restore_photos():
    restored = gallery.restore_photos(UPLOAD_FOLDER, requested_photos())
    worker.wake()  # in case a photo was deleted before it was checked
    return jsonify({'done': restored})


def save_photo(jpeg, taken):
    file_name = f"image_{taken:%Y%m%d_%H%M%S}_{uuid.uuid4().hex}.jpeg"
    file_path = os.path.join(UPLOAD_FOLDER, file_name)

    # Save under a temporary name first, so detection never reads half a photo
    with open(file_path + '.tmp', 'wb') as f:
        f.write(jpeg)
    os.replace(file_path + '.tmp', file_path)
    worker.wake()

    os.makedirs(os.path.join(UPLOAD_FOLDER, 'current'), exist_ok=True)
    with open(os.path.join(UPLOAD_FOLDER, 'current', 'now.jpeg'), 'wb') as f:
        f.write(jpeg)


@app.route('/upload', methods=['POST'])
def upload_file():
    """Receive a photo: a plain JPEG from the ESP-IDF firmware, or base64 in JSON from
    the CircuitPython version."""
    taken = datetime.datetime.now()
    if request.mimetype == 'image/jpeg':
        jpeg = request.get_data()
        # Photos can arrive late if the server was not reachable
        age = min(max(0, request.headers.get('X-Photo-Age-Ms', 0, type=int)), 7 * 86400 * 1000)
        taken -= datetime.timedelta(milliseconds=age)
        voltage = request.headers.get('X-Battery-Voltage', 0, type=float)
        if 2 < voltage < 5:
            db.insert_voltage(voltage)
    else:
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or 'image' not in data:
            return jsonify({"error": "No image part in the request"}), 400
        try:
            jpeg = base64.b64decode(data['image'])
        except (TypeError, ValueError) as e:
            return jsonify({"error": f"Failed to decode image: {e}"}), 400

    if not jpeg.startswith(b'\xff\xd8'):
        return jsonify({"error": "Not a JPEG photo"}), 400
    try:
        save_photo(jpeg, taken)
    except OSError as e:
        return jsonify({"error": f"Failed to save image: {e}"}), 500
    return jsonify({"message": "File uploaded successfully!"}), 200


@app.after_request
def inform_camera(response):
    """Tell the camera the time (local, so it needs no time zone) and the firmware on offer."""
    if request.path in ('/upload', '/upload_voltage'):
        now = datetime.datetime.now().astimezone()
        response.headers['X-Local-Time'] = int(now.timestamp() + now.utcoffset().total_seconds())
        firmware = camera_firmware.read_firmware()
        if firmware:
            response.headers['X-Firmware'] = firmware['id']
        running = request.headers.get('X-Firmware-Running', '')
        if re.fullmatch(r'[0-9a-f]{16}', running):
            db.set_camera_firmware(running)
    return response


@app.route('/firmware.bin')
def firmware_file():
    if not camera_firmware.read_firmware():
        abort(404)
    return send_file(camera_firmware.FILE, mimetype='application/octet-stream')


@app.route('/upload_gif', methods=['POST'])
def upload_gif():
    if 'file' not in request.files:
        return jsonify({"error": "No file part in the request"}), 400

    file = request.files['file']
    
    if file.filename == '':
        return jsonify({"error": "No selected file"}), 400

    # Get current time and generate a unique identifier for the file
    current_time = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")  # Format: YYYYMMDD_HHMMSS
    unique_id = uuid.uuid4().hex  # Generate a unique 32-character hex string
    
    # Save the uploaded file with a unique name
    file_name = f"file_{current_time}_{unique_id}.gif"
    file_path = os.path.join(UPLOAD_FOLDER, file_name)
    
    # Save the file to the server
    file.save(file_path)

    return jsonify({"message": "File uploaded successfully!", "file_name": file_name}), 200

if __name__ == '__main__':
    # Debug mode lets visitors run code on this computer. Use it for development only:
    # FEEDER_DEBUG=1 python app.py
    DEBUG = os.environ.get('FEEDER_DEBUG') == '1'
    empty_trash()
    # In debug mode Flask runs this file twice; only the second process serves requests.
    if not DEBUG or os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
        worker.start()
    app.run(host="0.0.0.0",port="5000",debug=DEBUG)
