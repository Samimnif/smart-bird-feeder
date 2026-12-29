// Settings that can be changed on the setup page. Kept when the firmware is updated.
#pragma once

#include <stdbool.h>

typedef struct {
    char ssid[33];
    char password[65];
    char server[101];     // without a slash at the end
    int night_start;      // hours; the same for both means no night
    int night_end;
    int focus;            // 0 to 255
    int exposure;         // -5 to 5
    int shots;            // 1 to MAX_SHOTS
    bool proven;          // these Wi-Fi and server settings have worked
} settings_t;

#define MAX_SHOTS 4

extern settings_t settings;

// Who this feeder is, for the server. The key is made up once and proves that a request
// really comes from this feeder.
extern char feeder_id[13];
extern char feeder_key[33];

// Also starts the flash storage that Wi-Fi needs
void settings_load(void);
bool settings_save(void);
