#include "display.h"

#include <stdio.h>

#include "board.h"
#include "display_draw.h"
#include "driver/spi_master.h"
#include "esp_check.h"
#include "esp_heap_caps.h"
#include "esp_lcd_io_spi.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_panel_st7789.h"
#include "esp_lcd_panel_vendor.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "qrcode.h"

static const char *TAG = "display";

#define ROWS_AT_ONCE 20

static esp_lcd_panel_handle_t panel;
static uint16_t *screen;    // the picture, in PSRAM
static uint16_t *rows;      // the part being sent
static SemaphoreHandle_t sent;

static bool on_sent(esp_lcd_panel_io_handle_t io, esp_lcd_panel_io_event_data_t *data, void *context)
{
    BaseType_t woken = pdFALSE;
    xSemaphoreGiveFromISR(sent, &woken);
    return woken;
}

static esp_err_t init(void)
{
    if (panel) {
        return ESP_OK;
    }
    screen = heap_caps_malloc(SCREEN * SCREEN * 2, MALLOC_CAP_SPIRAM);
    rows = heap_caps_malloc(SCREEN * ROWS_AT_ONCE * 2, MALLOC_CAP_DMA);
    sent = xSemaphoreCreateBinary();
    ESP_RETURN_ON_FALSE(screen && rows && sent, ESP_ERR_NO_MEM, TAG, "memory");

    const spi_bus_config_t bus = {
        .mosi_io_num = 35,
        .sclk_io_num = 36,
        .miso_io_num = -1,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = SCREEN * ROWS_AT_ONCE * 2,
    };
    ESP_RETURN_ON_ERROR(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO), TAG, "SPI");
    const esp_lcd_panel_io_spi_config_t io_config = {
        .cs_gpio_num = 39,
        .dc_gpio_num = 40,
        .pclk_hz = 40 * 1000 * 1000,
        .trans_queue_depth = 1,
        .lcd_cmd_bits = 8,
        .lcd_param_bits = 8,
        .on_color_trans_done = on_sent,
    };
    esp_lcd_panel_io_handle_t io;
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_io_spi(SPI2_HOST, &io_config, &io), TAG, "SPI device");
    const esp_lcd_panel_dev_config_t config = {
        .reset_gpio_num = -1,  // shared with the I/O expander, board_init() has done it
        .rgb_ele_order = LCD_RGB_ELEMENT_ORDER_RGB,
        .bits_per_pixel = 16,
    };
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_st7789(io, &config, &panel), TAG, "panel");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_reset(panel), TAG, "reset");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_init(panel), TAG, "init");
    // Same orientation as Adafruit's library
    ESP_RETURN_ON_ERROR(esp_lcd_panel_invert_color(panel, true), TAG, "invert");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_swap_xy(panel, true), TAG, "swap");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_mirror(panel, false, true), TAG, "mirror");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_set_gap(panel, 80, 0), TAG, "gap");
    return ESP_OK;
}

static bool show(void)
{
    for (int y = 0; y < SCREEN; y += ROWS_AT_ONCE) {
        // Black and white look the same in either byte order
        memcpy(rows, &screen[y * SCREEN], SCREEN * ROWS_AT_ONCE * 2);
        if (esp_lcd_panel_draw_bitmap(panel, 0, y, SCREEN, y + ROWS_AT_ONCE, rows) != ESP_OK
                || !xSemaphoreTake(sent, pdMS_TO_TICKS(500))) {
            ESP_LOGW(TAG, "No answer");
            return false;
        }
    }
    esp_lcd_panel_disp_on_off(panel, true);
    gpio_set_level(PIN_BACKLIGHT, 1);
    return true;
}

static void draw_qr(esp_qrcode_handle_t code)
{
    const int size = esp_qrcode_get_size(code);
    const int scale = 150 / size;
    const int left = (SCREEN - size * scale) / 2;
    for (int y = 0; y < size; y++) {
        for (int x = 0; x < size; x++) {
            if (esp_qrcode_get_module(code, x, y)) {
                draw_box(screen, left + x * scale, 28 + y * scale, scale, scale, BLACK);
            }
        }
    }
}

bool display_setup(const char *title, const char *network, const char *password, const char *address)
{
    if (init() != ESP_OK) {
        return false;
    }
    draw_box(screen, 0, 0, SCREEN, SCREEN, WHITE);
    draw_text(screen, 4, 2, title);

    char text[96];
    snprintf(text, sizeof(text), "WIFI:T:WPA;S:%s;P:%s;;", network, password);
    esp_qrcode_config_t config = ESP_QRCODE_CONFIG_DEFAULT();
    config.display_func = draw_qr;
    esp_qrcode_generate(&config, text);

    snprintf(text, sizeof(text), "Wi-Fi: %s", network);
    draw_text(screen, 184, 1, text);
    snprintf(text, sizeof(text), "Password: %s", password);
    draw_text(screen, 198, 1, text);
    draw_text(screen, 214, 2, address);
    return show();
}

void display_message(const char *line1, const char *line2)
{
    if (init() != ESP_OK) {
        return;
    }
    draw_box(screen, 0, 0, SCREEN, SCREEN, WHITE);
    draw_text(screen, 96, 2, line1);
    draw_text(screen, 124, 2, line2);
    show();
}
