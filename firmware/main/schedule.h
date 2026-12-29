// Day and night, as plain arithmetic so it can be tested on a computer.
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define DAY_S 86400

// Seconds from `now` (seconds since midnight) until the next time it is `hour` o'clock
static inline int32_t seconds_until(int32_t now, int hour)
{
    int32_t wait = hour * 3600 - now;
    return wait > 0 ? wait : wait + DAY_S;
}

static inline bool is_night(int32_t now, int start, int end)
{
    if (start == end) {
        return false;
    }
    // The end comes before the next start only during the night
    return seconds_until(now, end) < seconds_until(now, start);
}
