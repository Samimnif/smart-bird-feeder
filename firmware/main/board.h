// Adafruit MEMENTO: pins, power, battery and sleep.
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "driver/gpio.h"
#include "driver/i2c_master.h"

#define PIN_PIR        GPIO_NUM_17  // A0
#define PIN_SHUTTER    GPIO_NUM_0
#define PIN_BACKLIGHT  GPIO_NUM_45
#define PIN_TFT_RESET  GPIO_NUM_38  // also resets the I/O expander
#define PIN_CAM_PWDN   GPIO_NUM_21
#define PIN_CAM_RESET  GPIO_NUM_47
#define PIN_SDA        GPIO_NUM_34
#define PIN_SCL        GPIO_NUM_33
#define BOARD_I2C_PORT I2C_NUM_0

typedef enum {
    WAKE_TIMER,
    WAKE_PIR,
    WAKE_BUTTON,
    WAKE_BUTTON_HELD,  // for 3 seconds
} wake_t;

// Turn off everything the feeder does not use
void board_init(void);

int board_battery_mv(void);

// Connected to a computer (a plain charger cannot be told apart from no USB)
bool board_on_computer(void);

// After a reset: is the shutter button held within the first seconds?
bool board_setup_requested(void);

// Light sleep. Memory, camera settings and the clock are kept.
// Wakes when the PIR sensor reaches pir_level (-1: ignore it), by the shutter button,
// or after timeout_ms.
wake_t board_sleep(int64_t timeout_ms, int pir_level);

// Everything off; the program starts from the beginning afterwards
void board_deep_sleep(int64_t seconds) __attribute__((noreturn));
