# smart-bird-feeder
[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/I2I2150Y2E)
> [!NOTE]  
> Ongoing Project ...

| Parts | SC |
| ----- | ---- |
|Adafruit MEMENTO|       |
|   PIR Sensor      |       |

Here are some snapshots of the current webserver. They show demo data: the visits and numbers are made
up, and the same photo stands in for several species.

### Home Page
![Home page with the latest photo, today's birds and the batteries](/zreadme/home.png)

### Birds Page
![Birds page with every species seen so far](/zreadme/birds.png)
![Page of one species with its visiting hours and best photos](/zreadme/species.png)

### History Page
![History page with filters and all photos](/zreadme/history-page.png)

### Stats Page
![Stats page with charts of bird visits](/zreadme/stats-page.png)

### Feeders Page
![Feeders page with battery, last report and firmware of two feeders](/zreadme/feeders.png)

### Login Page
![Login page asking for the site password](/zreadme/login.png)

### Dark mode and phone
![Home page in dark mode](/zreadme/home-dark.png)
![Home page on a phone](/zreadme/home-phone.png)

## Camera firmware

- [`firmware/`](firmware/README.md): low-power ESP-IDF version
- `feeder-camera/`: the original CircuitPython version, which still works with the server

## Running the web server

Needs Python 3.11+ on a 64-bit system (Raspberry Pi OS 64-bit, Linux, Windows or an Apple Silicon Mac).

```bash
cd webserver-app
pip install -r requirements.txt
python download_models.py
python app.py
```

The site works without internet access and follows your device's light or dark mode.
Use **Display** in the header for text size, contrast, animation and an OpenDyslexic font.

Deleted photos stay in `static/uploads/trash` so you can undo. They are removed for good after a day,
the next time a photo is deleted or the server starts.

To delete many at once, choose **Select photos** on the History page. Shift-click selects a range.

Star a photo to keep it as a favourite. Favourites are never removed by a bulk delete, only one at a time.

The battery percentage is an estimate from the voltage the camera reports. It reads too low in the cold
and too high while charging.

### Password

The website asks for a password once on each device, which then stays logged in for a year. It is made up
at the first start, and shown in the terminal and in `webserver-app/site-password.txt`. To choose your
own, change that file. Everyone then has to log in again.

### Feeders

The **Feeders** page shows the battery, the last report and the firmware version of each feeder. You can
also approve new feeders and update their firmware there. With more than one feeder, the menu at the top
of the other pages chooses which one to show.

### Species detection

The server identifies birds in the background after each upload, and also checks photos you already have.
Results appear on the History and Stats pages:

- **Species name:** the bird was identified.
- **Maybe / Unknown visitor:** someone is there, but the species is a guess or can't be told. These are left out of the species counts.
  Open the photo to name the bird yourself. Your names count in the stats and are never overwritten.
- **No bird:** likely a false trigger.

For better results, copy `species.example.txt` to `species.txt` and list the birds in your area.
To test a single photo, run `python species_detector.py photo.jpg`.

Counts are photos, not individual birds, so one long visit can add several.
The models are from [Google Coral](https://github.com/google-coral/test_data) (Apache 2.0).
