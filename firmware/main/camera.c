#include "camera.h"

#include <string.h>

#include "board.h"
#include "esp_camera.h"
#include "esp_camera_af.h"
#include "esp_check.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdkconfig.h"
#include "settings.h"

static const char *TAG = "camera";

static const camera_config_t CONFIG = {
    .pin_pwdn = PIN_CAM_PWDN,
    .pin_reset = PIN_CAM_RESET,
    .pin_xclk = 8,
    .pin_sccb_sda = -1,  // shares the board's I2C bus
    .pin_sccb_scl = -1,
    .sccb_i2c_port = BOARD_I2C_PORT,
    .pin_d7 = 7,
    .pin_d6 = 9,
    .pin_d5 = 10,
    .pin_d4 = 12,
    .pin_d3 = 14,
    .pin_d2 = 16,
    .pin_d1 = 15,
    .pin_d0 = 13,
    .pin_vsync = 5,
    .pin_href = 6,
    .pin_pclk = 11,
    .xclk_freq_hz = 20000000,
    .ledc_timer = LEDC_TIMER_0,
    .ledc_channel = LEDC_CHANNEL_0,
    .pixel_format = PIXFORMAT_JPEG,
    .frame_size = FRAMESIZE_SVGA,
    .jpeg_quality = 10,
    .fb_count = 2,
    .fb_location = CAMERA_FB_IN_PSRAM,
    .grab_mode = CAMERA_GRAB_LATEST,
};

static bool ready;

static void set_reg(int reg, int value)
{
    sensor_t *sensor = esp_camera_sensor_get();
    sensor->set_reg(sensor, reg, 0xFF, value);
}

// Birds sit at the bottom of the picture in front of a bright sky. Weigh the exposure
// towards the lower half: 4 rows of 4 zones, two zones per register.
static void expose_for_birds(void)
{
    static const uint8_t row_weight[4] = {0x11, 0x11, 0x44, 0x88};
    for (int row = 0; row < 4; row++) {
        set_reg(0x5688 + 2 * row, row_weight[row]);
        set_reg(0x5689 + 2 * row, row_weight[row]);
    }
}

// Move the lens to a fixed position, through the sensor's focus controller
static void set_focus(int position)
{
    sensor_t *sensor = esp_camera_sensor_get();
    set_reg(0x3027, 0x00);
    set_reg(0x3028, position);
    set_reg(0x3023, 0x01);  // cleared by the controller when it is done
    set_reg(0x3022, 0x1A);
    for (int i = 0; i < 20; i++) {
        if (sensor->get_reg(sensor, 0x3023, 0xFF) == 0) {
            return;
        }
        vTaskDelay(pdMS_TO_TICKS(5));
    }
    ESP_LOGW(TAG, "Focus did not respond");
}

static void standby(bool on)
{
    gpio_set_level(PIN_CAM_PWDN, on);
    if (!on) {
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}

esp_err_t camera_init(void)
{
    if (ready) {
        esp_camera_deinit();
        ready = false;
    }
    const esp_err_t error = esp_camera_init(&CONFIG);
    if (error != ESP_OK) {
        gpio_set_level(PIN_CAM_PWDN, 1);
        return error;
    }
    ready = true;
    gpio_sleep_sel_dis(PIN_CAM_PWDN);
    gpio_sleep_sel_dis(PIN_CAM_RESET);

    // Same picture settings as the CircuitPython version
    sensor_t *sensor = esp_camera_sensor_get();
    sensor->set_hmirror(sensor, 0);
    sensor->set_vflip(sensor, 1);
    sensor->set_saturation(sensor, 3);
    expose_for_birds();

    const esp_camera_af_config_t focus = {.mode = ESP_CAMERA_AF_MODE_MANUAL, .timeout_ms = 1000};
    if (esp_camera_af_init(sensor, &focus) == ESP_OK) {
        set_focus(settings.focus);
    } else {
        ESP_LOGW(TAG, "Focus is not available");
    }
    standby(true);
    return ESP_OK;
}

// Take the first frame that started after `not_before`
static bool take(photo_t *photo, int64_t not_before)
{
    for (;;) {
        camera_fb_t *frame = esp_camera_fb_get();
        if (!frame) {
            return false;
        }
        const int64_t time = frame->timestamp.tv_sec * 1000000LL + frame->timestamp.tv_usec;
        if (time < not_before) {
            esp_camera_fb_return(frame);
            continue;
        }
        photo->jpeg = heap_caps_malloc(frame->len, MALLOC_CAP_SPIRAM);
        if (photo->jpeg) {
            memcpy(photo->jpeg, frame->buf, frame->len);
            photo->size = frame->len;
            photo->taken_us = time;
        }
        esp_camera_fb_return(frame);
        return photo->jpeg != NULL;
    }
}

int camera_shoot(photo_t *photos, int count)
{
    if (!ready && camera_init() != ESP_OK) {
        return 0;
    }
    const int64_t start = esp_timer_get_time();
    standby(false);
    sensor_t *sensor = esp_camera_sensor_get();
    sensor->set_ae_level(sensor, settings.exposure);
    set_focus(settings.focus);

    int taken = 0;
    int64_t next = start + CONFIG_FEEDER_SETTLE_MS * 1000LL;
    while (taken < count && take(&photos[taken], next)) {
        ESP_LOGI(TAG, "Photo %d: %u bytes, %lld ms after waking", taken + 1,
                 (unsigned)photos[taken].size, (long long)(photos[taken].taken_us - start) / 1000);
        next = photos[taken].taken_us + CONFIG_FEEDER_SHOT_INTERVAL_MS * 1000LL;
        taken++;
    }
    standby(true);

    if (taken == 0) {
        ESP_LOGW(TAG, "No photo, the camera will be set up again");
        esp_camera_deinit();
        ready = false;
    }
    return taken;
}
