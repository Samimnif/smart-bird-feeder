#pragma once

#include <stdbool.h>
#include "camera.h"

void network_init(void);

// Turn Wi-Fi on and connect. Call network_down() afterwards in any case.
bool network_up(void);
void network_down(void);

typedef enum {
    SEND_OK,
    SEND_RETRY,     // server not reachable, try again later
    SEND_REFUSED,   // the server does not want this photo
} send_t;

send_t network_send_photo(const photo_t *photo, int battery_mv);
send_t network_send_battery(int battery_mv);

// Firmware the server offers, or an empty string
const char *network_offered_firmware(void);
bool network_download_firmware(void);

// Local time as reported by the server: seconds since midnight, or -1 if not known yet
int network_local_time(void);
