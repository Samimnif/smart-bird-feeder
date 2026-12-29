#pragma once

// Open the feeder's own Wi-Fi network with a page for all settings, and show on the screen
// how to join it. `problem` is shown on the page, or NULL. Restarts when done.
void setup_run(const char *problem) __attribute__((noreturn));
