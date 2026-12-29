#pragma once

#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

typedef struct {
    uint8_t *jpeg;      // free() after use
    size_t size;
    int64_t taken_us;   // esp_timer time
} photo_t;

// Set up the camera and leave it on standby
esp_err_t camera_init(void);

// Wake the camera, take up to `count` photos and return to standby.
// Returns the number of photos taken.
int camera_shoot(photo_t *photos, int count);
