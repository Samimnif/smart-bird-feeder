# Feeder firmware (ESP-IDF)

Low-power firmware for the Adafruit MEMENTO with a PIR sensor on **A0**. It replaces the
CircuitPython code in `feeder-camera/`.

- **Day:** the chip is in light sleep with the camera on standby. Movement wakes it, it takes
  photos, sends them over Wi-Fi and goes back to sleep.
- **Night:** everything is off until morning.
- **Server unreachable:** the newest 8 photos are kept and sent later with the right time.
  They are lost if the feeder loses power, or if the server is still unreachable when night starts.
- **Shutter button:** press it for a test photo during the day, or hold it for 3 seconds to open
  the setup on the screen.

## Before you start

Update and restart the web server first. The firmware needs the new `/upload`, and takes the
time of day from the server.

Installing this erases CircuitPython and the files on the board. To be able to go back, save
the whole flash first (hold the shutter button, press reset, then release the shutter button):

```bash
esptool.py --chip esp32s3 read_flash 0 0x400000 memento-backup.bin
```

To restore it later:

```bash
esptool.py --chip esp32s3 write_flash 0 memento-backup.bin
```

The backup contains your Wi-Fi password, so don't share or commit it.

## Install

You need [ESP-IDF 5.5](https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32s3/get-started/).
If you built an earlier version of this firmware, delete your old `sdkconfig` first, because the
flash layout and options have changed.

Hold the shutter button, press reset, release the shutter button, and then:

```bash
idf.py flash monitor
```

in an ESP-IDF terminal, in this folder. Press reset once more if the log does not start. Unplug the board for a moment too, so that
LEDs left on by CircuitPython go out.

## Setup on the screen

Without saved Wi-Fi details, the feeder starts its setup:

1. Scan the QR code on the screen with your phone to join the feeder's own Wi-Fi network. Your phone
   may warn that it has no internet. Stay connected.
2. The setup page should open by itself. If not, open `http://192.168.4.1`.
3. Choose your home Wi-Fi (2.4 GHz only) and enter the address of the web server, for example
   `http://192.168.68.85:5000`.
4. Take test photos to aim the camera and to set the focus and brightness.
5. Save. If the feeder cannot connect, the setup opens again and says what went wrong.

To open it later, hold the shutter button for 3 seconds during the day. At night, press reset, and
then hold the shutter button within 3 seconds **after** letting go of reset. Do not hold it while
pressing reset, as that starts the USB flash mode.

The setup closes after 10 minutes without use. Press reset to start again.

## First test

To follow the log over USB, turn on **Never sleep** under **Bird feeder** in `idf.py menuconfig`.


1. With **Never sleep** on, the log should show the Wi-Fi connection and `/upload_voltage ... status 200`.
2. Wave at the sensor or press the shutter button. The photos should appear on the web page.
3. Turn **Never sleep** off and flash again. The USB connection now drops whenever the chip
   sleeps, which is normal. To flash again, use the shutter and reset buttons as above.

It is night from 19:00 to 8:00 by default, and the feeder then goes to sleep right after its
first contact with the server. Set both hours to the same value to test in the evening.

## Update over Wi-Fi

The first installation has to be done over USB. After that, raise the number in `version.txt`, build
the new version, and upload `build/bird_feeder.bin` on the **Feeders** page of the website:

```bash
idf.py build
```

Choose there which feeder gets which version. A feeder installs it the next time it contacts the
server: after a visit, with its regular battery report (every hour by default), or in the morning.
To do it right away, press the shutter button by day.

- A new version must reach the server after installing. If it cannot, the feeder returns to the previous version and does not try that file again.
- Updates wait while the battery is below 3.6 V.
- What you saved in the setup is kept. Leave the Wi-Fi name and password in `menuconfig` empty:
  anything entered there becomes part of the firmware file.

## More than one feeder

Every feeder identifies itself with its own secret key. A new one appears on the **Feeders** page and
has to be approved there. It keeps its newest 8 photos until then.

A feeder in another place reaches the web server over the internet. Use an `https://` address for
that, for example from Cloudflare Tunnel or Tailscale Funnel. With `http://`, others on the way can
see the photos and the key, and could send the feeder their own firmware.

## Settings worth trying

Most are on the setup page. The others are in `idf.py menuconfig`, under **Bird feeder**.

| Problem | Setting |
| --- | --- |
| Birds too dark | Raise **Brightness** |
| Birds gone before the photo | Lower **Time to adjust the exposure** |
| Birds not fully in view | More **Photos per visit**, or a longer time between them |
| Blurry birds | Change **Focus position** |
| Birds missed in the early morning or evening | Change the night hours |

## Measuring the battery life

Put a USB power meter or a multimeter in series with the battery and note the current while the
feeder waits by day and at night. The chip itself needs well under 1 mA in light sleep, so if you
measure much more, other parts of the board (such as the LEDs) are using it.
