import functools
import os
import posixpath
import re
from flask import Flask, abort, g, render_template, request, redirect, send_file, session, url_for, flash, jsonify
from werkzeug.utils import secure_filename
import base64
import datetime
import ipaddress
import uuid
from sql_database import *
from detection_worker import DetectionWorker
import auth
import battery
import camera_firmware
import feeders
import gallery

app = Flask(__name__)

UPLOAD_FOLDER = 'static/uploads'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16 MB limit

db = VoltageDB()
detections = DetectionDB()
feeder_db = feeders.FeederDB()

app.secret_key = auth.session_key()
app.config.update(
    PERMANENT_SESSION_LIFETIME=datetime.timedelta(days=365),
    SESSION_COOKIE_NAME='bird-feeder',
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',  # other sites cannot act in the visitor's name
)
login_guard = auth.Guard()

# Used by the feeders themselves, which identify in their own way
FEEDER_ENDPOINTS = {'upload_file', 'upload_voltage', 'upload_gif', 'firmware_file'}


@app.before_request
def require_login():
    if request.endpoint in FEEDER_ENDPOINTS or request.endpoint == 'login':
        return None
    if request.endpoint == 'static':
        # Normalised first, so that css/../uploads does not count as css
        file = posixpath.normpath(request.view_args['filename'])
        if file == 'favicon.svg' or file.split('/')[0] in ('css', 'js', 'fonts', 'vendor'):
            return None
    if session.get('login') == auth.password_mark():
        return None
    if request.method != 'GET' or request.endpoint in ('static', 'photo_names'):
        abort(401)
    return redirect(url_for('login', next=request.full_path.rstrip('?')))


@app.route('/login', methods=['GET', 'POST'])
def login():
    target = request.args.get('next', '')
    if not re.fullmatch(r'/(?![/\\])[^\\\r\n]*', target):
        target = url_for('main_page')
    problem = None
    if request.method == 'POST':
        address = request.remote_addr
        if login_guard.blocked(address):
            problem = 'Too many wrong attempts. Try again in 15 minutes.'
        elif login_guard.check(address, request.form.get('password', '')):
            session.clear()
            session.permanent = True
            session['login'] = auth.password_mark()
            return redirect(target)
        else:
            problem = 'That password is not right.'
    return render_template('login.html', title="Log in", problem=problem), 403 if problem else 200


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return redirect(url_for('login'))


def approved_feeders():
    return [f for f in feeder_db.all() if f['state'] == feeders.APPROVED]


def selected_feeder():
    """Number of the feeder to show, or None for all of them."""
    chosen = session.get('feeder')
    known = [f['id'] for f in approved_feeders()]
    if len(known) == 1:
        return known[0]
    return chosen if chosen in known else None


@app.context_processor
def feeder_choice():
    if request.endpoint == 'login':
        return {}
    everyone = feeder_db.all()
    approved = [f for f in everyone if f['state'] == feeders.APPROVED]
    return {'feeders': approved, 'selected_feeder': selected_feeder(),
            'feeder_names': {f['id']: f['name'] for f in everyone},
            'waiting_feeders': sum(f['state'] == feeders.PENDING for f in everyone)}


@app.route('/show-feeder', methods=['POST'])
def show_feeder():
    session['feeder'] = request.form.get('feeder', type=int)
    back = request.form.get('back', '')
    allowed = {url_for(page) for page in ('main_page', 'birds_page', 'history', 'stats_page')}
    return redirect(back if back in allowed else url_for('main_page'))


def load_detector():
    from species_detector import SpeciesDetector
    return SpeciesDetector()


worker = DetectionWorker(UPLOAD_FOLDER, detections, load_detector)

# Allowed image extensions
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def get_photos(every_feeder=False):
    photos = gallery.list_photos(UPLOAD_FOLDER, detections.get_results(),
                                 detections.get_favourites(), feeder_db.photo_feeders())
    selected = None if every_feeder else selected_feeder()
    return [p for p in photos if p['feeder'] == selected] if selected else photos


def feeder_batteries():
    """[(feeder, battery state)] of the feeders being shown."""
    selected = selected_feeder()
    return [(f, battery.describe(db.get_latest(f['id']))) for f in approved_feeders()
            if selected in (None, f['id'])]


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
        batteries=feeder_batteries())


@app.route('/stats')
def stats_page():
    selected = request.args.get('range', '7')
    if selected not in gallery.RANGES:
        selected = '7'
    days = gallery.RANGES[selected][1]
    stats = gallery.build_stats(get_photos(), days)
    batteries = feeder_batteries()
    # Voltages of several feeders in one line would make no sense
    single = len(batteries) == 1
    stats['charts']['battery'] = db.get_history(batteries[0][0]['id'], days) if single else []
    return render_template('stats.html', title="Stats", stats=stats, ranges=gallery.RANGES,
                           selected=selected, batteries=batteries)


def sending_feeder():
    """The feeder that sends this request. Stops the request if it is not allowed to."""
    hardware = request.headers.get('X-Feeder-Id', '')
    key = request.headers.get('X-Feeder-Key', '')
    if (hardware or key) and not (re.fullmatch(r'[0-9a-f]{12}', hardware)
                                  and re.fullmatch(r'[0-9a-f]{32}', key)):
        abort(403)
    try:
        from_home = ipaddress.ip_address(request.remote_addr).is_private
    except ValueError:
        from_home = False
    feeder = feeder_db.identify(hardware, key, from_home)
    if not feeder or feeder['state'] == feeders.BLOCKED:
        abort(403)

    def header(name, pattern):
        value = request.headers.get(name, '')
        return value if re.fullmatch(pattern, value) else None

    feeder_db.seen(feeder['id'], header('X-Firmware-Running', r'[0-9a-f]{16}'),
                   header('X-Firmware-Version', r'[\w.+-]{1,31}'),
                   header('X-Firmware-Failed', r'[0-9a-f]{16}'))
    g.feeder = feeder
    return feeder


@app.route('/upload_voltage', methods=['POST'])
def upload_voltage():
    feeder = sending_feeder()
    data = request.get_json(silent=True)
    try:
        voltage = float(data['voltage'])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "Invalid voltage value"}), 400
    if feeder['state'] == feeders.PENDING:
        return jsonify({"message": "This feeder has to be approved on the website"}), 202
    if 2 < voltage < 5:
        db.insert_voltage(voltage, feeder['id'])
    return jsonify({"message": "Voltage saved"}), 200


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
        if any(p['name'] == filename for p in get_photos(every_feeder=True)):
            session['feeder'] = None  # it is from another feeder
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


def save_photo(jpeg, taken, feeder):
    file_name = f"image_{taken:%Y%m%d_%H%M%S}_{uuid.uuid4().hex}.jpeg"
    file_path = os.path.join(UPLOAD_FOLDER, file_name)

    # Save under a temporary name first, so detection never reads half a photo
    with open(file_path + '.tmp', 'wb') as f:
        f.write(jpeg)
    feeder_db.add_photo(file_name, feeder['id'])
    os.replace(file_path + '.tmp', file_path)
    worker.wake()

    os.makedirs(os.path.join(UPLOAD_FOLDER, 'current'), exist_ok=True)
    with open(os.path.join(UPLOAD_FOLDER, 'current', 'now.jpeg'), 'wb') as f:
        f.write(jpeg)


@app.route('/upload', methods=['POST'])
def upload_file():
    """Receive a photo: a plain JPEG from the ESP-IDF firmware, or base64 in JSON from
    the CircuitPython version."""
    feeder = sending_feeder()
    if feeder['state'] == feeders.PENDING:
        # The feeder keeps its photos and tries again, so they arrive once it is approved
        return jsonify({"error": "This feeder has to be approved on the website"}), 503
    taken = datetime.datetime.now()
    if request.mimetype == 'image/jpeg':
        jpeg = request.get_data()
        # Photos can arrive late if the server was not reachable
        age = min(max(0, request.headers.get('X-Photo-Age-Ms', 0, type=int)), 7 * 86400 * 1000)
        taken -= datetime.timedelta(milliseconds=age)
        voltage = request.headers.get('X-Battery-Voltage', 0, type=float)
        if 2 < voltage < 5:
            db.insert_voltage(voltage, feeder['id'])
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
        save_photo(jpeg, taken, feeder)
    except OSError as e:
        return jsonify({"error": f"Failed to save image: {e}"}), 500
    return jsonify({"message": "File uploaded successfully!"}), 200


@app.after_request
def inform_camera(response):
    """Tell the camera the time (local, so it needs no time zone) and the firmware chosen for it."""
    if request.endpoint in ('upload_file', 'upload_voltage'):
        now = datetime.datetime.now().astimezone()
        response.headers['X-Local-Time'] = int(now.timestamp() + now.utcoffset().total_seconds())
        feeder = g.get('feeder')
        if feeder and feeder['state'] == feeders.APPROVED and camera_firmware.path(feeder['target']):
            response.headers['X-Firmware'] = feeder['target']
    return response


@app.route('/firmware.bin')
def firmware_file():
    """The version chosen for the feeder that asks."""
    feeder = sending_feeder()
    path = camera_firmware.path(feeder['target']) if feeder['state'] == feeders.APPROVED else None
    if not path:
        abort(404)
    return send_file(path, mimetype='application/octet-stream')


def update_status(feeder, state):
    """(text, Bootstrap colour) for the update of a feeder."""
    target = feeder['target']
    if not target:
        return None
    if feeder['running'] == target:
        return 'Up to date', 'success'
    if feeder['failed'] == target:
        return 'Failed, went back to the previous version', 'danger'
    if state and 2.5 < state['voltage'] < 3.6:
        return 'Waiting for the battery to reach 3.6 V', 'warning'
    return 'Waiting for the feeder to report in', 'info'


@app.route('/feeders')
def feeders_page():
    rows = []
    for feeder in feeder_db.all():
        state = battery.describe(db.get_latest(feeder['id']))
        rows.append({**feeder, 'battery': state, 'progress': update_status(feeder, state)})
    versions = camera_firmware.available()
    return render_template('feeders.html', title="Feeders", rows=rows, versions=versions,
                           version_names={v['id']: v['version'] for v in versions},
                           problem=session.pop('problem', None), done=session.pop('done', None))


def known_feeder(feeder_id):
    return feeder_db.get(feeder_id) or abort(404)


@app.route('/feeders/<int:feeder_id>', methods=['POST'])
def change_feeder(feeder_id):
    feeder = known_feeder(feeder_id)
    action = request.form.get('action')
    if action == 'rename':
        name = ' '.join(request.form.get('name', '').split())[:40]
        if name:
            feeder_db.rename(feeder_id, name)
    elif action == 'approve' and feeder['state'] == feeders.PENDING:
        replaces = request.form.get('replaces', type=int)
        if replaces:
            known_feeder(replaces)
            feeder_db.replace(feeder_id, replaces)
        else:
            feeder_db.set_state(feeder_id, feeders.APPROVED)
    elif action == 'block':
        feeder_db.set_state(feeder_id, feeders.BLOCKED)
    elif action == 'unblock' and feeder['state'] == feeders.BLOCKED:
        feeder_db.set_state(feeder_id, feeders.APPROVED)
    elif action == 'update':
        target = request.form.get('firmware') or None
        if target and not camera_firmware.path(target):
            abort(404)
        feeder_db.set_target([feeder_id], target)
    else:
        abort(400)
    return redirect(url_for('feeders_page'))


@app.route('/firmware', methods=['POST'])
def add_firmware():
    file = request.files.get('file')
    try:
        info = camera_firmware.add(file.read() if file else b'')
    except ValueError as e:
        session['problem'] = str(e)
        return redirect(url_for('feeders_page'))
    session['done'] = f"Version {info['version']} added."
    if request.form.get('install'):
        feeder_db.set_target([f['id'] for f in approved_feeders()], info['id'])
        session['done'] += ' The feeders install it the next time they report in.'
    return redirect(url_for('feeders_page'))


@app.route('/firmware/<firmware_id>/delete', methods=['POST'])
def delete_firmware(firmware_id):
    camera_firmware.remove(firmware_id)
    feeder_db.forget_firmware(firmware_id)
    return redirect(url_for('feeders_page'))


@app.route('/upload_gif', methods=['POST'])
def upload_gif():
    if sending_feeder()['state'] != feeders.APPROVED:
        abort(403)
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
    auth.site_password()  # shown at the first start
    empty_trash()
    # In debug mode Flask runs this file twice; only the second process serves requests.
    if not DEBUG or os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
        worker.start()
    app.run(host="0.0.0.0",port="5000",debug=DEBUG)
