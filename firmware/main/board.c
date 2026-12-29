#include "board.h"

#include "driver/usb_serial_jtag.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_check.h"
#include "esp_log.h"
#include "esp_sleep.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdkconfig.h"

static const char *TAG = "board";

#define HOLD_US 3000000  // hold the shutter button this long for setup

// AW9523 I/O expander: speaker amplifier on P0_0, SD card power on P1_1 (off when high)
#define EXPANDER_ADDRESS 0x58

#define BATTERY_CHANNEL ADC_CHANNEL_3  // GPIO4, behind a divider that halves the voltage

static void output(gpio_num_t pin, int level)
{
    gpio_set_level(pin, level);
    gpio_set_direction(pin, GPIO_MODE_OUTPUT);
    gpio_hold_dis(pin);  // held during deep sleep
    gpio_sleep_sel_dis(pin);  // keep the level in light sleep
}

static esp_err_t expander_init(void)
{
    const i2c_master_bus_config_t bus_config = {
        .i2c_port = BOARD_I2C_PORT,
        .sda_io_num = PIN_SDA,
        .scl_io_num = PIN_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    i2c_master_bus_handle_t bus;
    ESP_RETURN_ON_ERROR(i2c_new_master_bus(&bus_config, &bus), TAG, "I2C bus");

    const i2c_device_config_t device_config = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = EXPANDER_ADDRESS,
        .scl_speed_hz = 400000,
    };
    i2c_master_dev_handle_t expander;
    ESP_RETURN_ON_ERROR(i2c_master_bus_add_device(bus, &device_config, &expander), TAG, "expander");

    static const uint8_t setup[][2] = {
        {0x11, 0x10},  // port 0 drives high as well as low
        {0x02, 0x00},  // speaker amplifier off
        {0x03, 0x02},  // SD card power off
        {0x04, 0xFE},  // the rest are inputs
        {0x05, 0xFD},
    };
    for (size_t i = 0; i < sizeof(setup) / sizeof(setup[0]); i++) {
        ESP_RETURN_ON_ERROR(i2c_master_transmit(expander, setup[i], 2, 50), TAG, "expander setup");
    }
    return ESP_OK;
}

void board_init(void)
{
    output(PIN_BACKLIGHT, 0);
    output(PIN_CAM_PWDN, 1);

    // Resetting the display leaves it in its own sleep mode
    output(PIN_TFT_RESET, 0);
    vTaskDelay(pdMS_TO_TICKS(10));
    output(PIN_TFT_RESET, 1);
    vTaskDelay(pdMS_TO_TICKS(10));

    const gpio_config_t pir = {
        .pin_bit_mask = 1ULL << PIN_PIR,
        .mode = GPIO_MODE_INPUT,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,
    };
    const gpio_config_t shutter = {
        .pin_bit_mask = 1ULL << PIN_SHUTTER,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&pir));
    ESP_ERROR_CHECK(gpio_config(&shutter));
    gpio_sleep_sel_dis(PIN_PIR);
    gpio_sleep_sel_dis(PIN_SHUTTER);

    if (expander_init() != ESP_OK) {
        ESP_LOGW(TAG, "Expander not found, the speaker and SD card may use power");
    }
}

int board_battery_mv(void)
{
    adc_oneshot_unit_handle_t adc = NULL;
    adc_cali_handle_t calibration = NULL;
    int total = 0, count = 0;

    const adc_oneshot_unit_init_cfg_t unit = {.unit_id = ADC_UNIT_1};
    const adc_oneshot_chan_cfg_t channel = {.atten = ADC_ATTEN_DB_12, .bitwidth = ADC_BITWIDTH_DEFAULT};
    const adc_cali_curve_fitting_config_t curve = {
        .unit_id = ADC_UNIT_1,
        .chan = BATTERY_CHANNEL,
        .atten = ADC_ATTEN_DB_12,
        .bitwidth = ADC_BITWIDTH_DEFAULT,
    };
    if (adc_oneshot_new_unit(&unit, &adc) == ESP_OK
            && adc_oneshot_config_channel(adc, BATTERY_CHANNEL, &channel) == ESP_OK
            && adc_cali_create_scheme_curve_fitting(&curve, &calibration) == ESP_OK) {
        for (int i = 0; i < 16; i++) {
            int mv;
            if (adc_oneshot_get_calibrated_result(adc, calibration, BATTERY_CHANNEL, &mv) == ESP_OK) {
                total += mv;
                count++;
            }
        }
    }
    if (calibration) {
        adc_cali_delete_scheme_curve_fitting(calibration);
    }
    if (adc) {
        adc_oneshot_del_unit(adc);
    }
    return count ? 2 * total / count : 0;
}

bool board_on_computer(void)
{
    return usb_serial_jtag_is_connected();
}

static wake_t wake_reason(int pir_level)
{
    if (gpio_get_level(PIN_SHUTTER) == 0) {
        const int64_t pressed = esp_timer_get_time();
        while (gpio_get_level(PIN_SHUTTER) == 0) {
            if (esp_timer_get_time() - pressed > HOLD_US) {
                return WAKE_BUTTON_HELD;
            }
            vTaskDelay(pdMS_TO_TICKS(20));
        }
        return WAKE_BUTTON;
    }
    if (pir_level >= 0 && gpio_get_level(PIN_PIR) == pir_level) {
        return WAKE_PIR;
    }
    return WAKE_TIMER;
}

bool board_setup_requested(void)
{
    if (esp_reset_reason() == ESP_RST_DEEPSLEEP || esp_reset_reason() == ESP_RST_SW) {
        return false;
    }
    for (int i = 0; i < 150; i++) {
        if (gpio_get_level(PIN_SHUTTER) == 0) {
            return wake_reason(-1) == WAKE_BUTTON_HELD;
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }
    return false;
}

wake_t board_sleep(int64_t timeout_ms, int pir_level)
{
    const int64_t end = esp_timer_get_time() + timeout_ms * 1000;
    for (;;) {
        const wake_t reason = wake_reason(pir_level);
        const int64_t left = end - esp_timer_get_time();
        if (reason != WAKE_TIMER || left < 1000) {
            return reason;
        }

#if CONFIG_FEEDER_KEEP_AWAKE
        vTaskDelay(pdMS_TO_TICKS(20));
#else
        if (pir_level >= 0) {
            gpio_wakeup_enable(PIN_PIR, pir_level ? GPIO_INTR_HIGH_LEVEL : GPIO_INTR_LOW_LEVEL);
        } else {
            gpio_wakeup_disable(PIN_PIR);
        }
        gpio_wakeup_enable(PIN_SHUTTER, GPIO_INTR_LOW_LEVEL);
        esp_sleep_enable_gpio_wakeup();
        esp_sleep_enable_timer_wakeup(left);
        if (esp_light_sleep_start() != ESP_OK) {
            vTaskDelay(pdMS_TO_TICKS(20));
        } else if (esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_GPIO && pir_level >= 0
                   && gpio_get_level(PIN_SHUTTER) == 1) {
            return WAKE_PIR;  // even if the signal was too short to still be there
        }
#endif
    }
}

void board_deep_sleep(int64_t seconds)
{
    ESP_LOGI(TAG, "Deep sleep for %lld minutes", (long long)seconds / 60);
#if CONFIG_FEEDER_KEEP_AWAKE
    vTaskDelay(pdMS_TO_TICKS(seconds * 1000));
    esp_restart();
#else
    // Keep the camera and the backlight off
    gpio_set_level(PIN_CAM_PWDN, 1);
    gpio_set_level(PIN_BACKLIGHT, 0);
    gpio_hold_en(PIN_CAM_PWDN);
    gpio_hold_en(PIN_BACKLIGHT);
    gpio_hold_en(PIN_TFT_RESET);
    gpio_deep_sleep_hold_en();
    esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL);
    esp_sleep_enable_timer_wakeup(seconds * 1000000);
    esp_deep_sleep_start();
#endif
}
