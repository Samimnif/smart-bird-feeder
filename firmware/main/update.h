// Updates over Wi-Fi. The server offers a firmware file, the feeder installs it.
#pragma once

#include <stdbool.h>

#define FIRMWARE_ID_SIZE 17  // start of the build's hash as text

const char *update_running_id(void);
const char *update_running_version(void);

// The version that had to be undone, or an empty string
const char *update_failed_id(void);

// A new version has to prove itself by reaching the server. If the feeder restarts
// before that, the previous version starts again.
bool update_unconfirmed(void);
void update_confirm(void);

// Return to the previous version and restart
void update_undo(void);

// Install the version the server offers, if it is a different one. Restarts on success.
void update_install(void);
