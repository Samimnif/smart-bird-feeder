# Feeder firmware (ESP-IDF)

Low-power firmware for the Adafruit MEMENTO with a PIR sensor on **A0**. It replaces the
CircuitPython code in `feeder-camera/`.

- **Day:** the chip is in light sleep with the camera on standby. Movement wakes it, it takes
  photos, sends them over Wi-Fi and goes back to sleep.
- **Night:** everything is off until morning.
- **Server unreachable:** the newest 8 photos are kept and sent later with the right time.
  They are lost if the feeder loses power, or if the server is still unreachable when night starts.
- **Shutter button:** takes a test photo during the day.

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
In an ESP-IDF terminal, in this folder:

```bash
idf.py menuconfig
```

Open **Bird feeder** and set the Wi-Fi name, password and server address. They are saved in
`sdkconfig`, which git ignores. For the first test, also turn on **Never sleep**.

Hold the shutter button, press reset, release the shutter button, and then:

```bash
idf.py flash monitor
```

Press reset once more if the log does not start. Unplug the board for a moment too, so that
LEDs left on by CircuitPython go out.

## First test

1. With **Never sleep** on, the log should show the Wi-Fi connection and `/upload_voltage ... status 200`.
2. Wave at the sensor or press the shutter button. The photos should appear on the web page.
3. Turn **Never sleep** off and flash again. The USB connection now drops whenever the chip
   sleeps, which is normal. To flash again, use the shutter and reset buttons as above.

It is night from 19:00 to 8:00 by default, and the feeder then goes to sleep right after its
first contact with the server. Set both hours to the same value to test in the evening.

## Settings worth trying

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
