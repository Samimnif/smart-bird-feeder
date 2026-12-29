#include "settings.h"

#include <stdio.h>
#include <string.h>

#include "esp_check.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_random.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "sdkconfig.h"

static const char *TAG = "settings";

// menuconfig gives the values for a feeder that was never set up
settings_t settings = {
    .ssid = CONFIG_FEEDER_WIFI_SSID,
    .password = CONFIG_FEEDER_WIFI_PASSWORD,
    .server = CONFIG_FEEDER_SERVER_URL,
    .night_start = CONFIG_FEEDER_NIGHT_START,
    .night_end = CONFIG_FEEDER_NIGHT_END,
    .focus = CONFIG_FEEDER_FOCUS,
    .exposure = CONFIG_FEEDER_EXPOSURE,
    .shots = CONFIG_FEEDER_SHOTS,
};

char feeder_id[13];
char feeder_key[33];

static void load_identity(void)
{
    uint8_t mac[6];
    ESP_ERROR_CHECK(esp_read_mac(mac, ESP_MAC_WIFI_STA));
    for (int i = 0; i < 6; i++) {
        snprintf(&feeder_id[2 * i], 3, "%02x", mac[i]);
    }

    nvs_handle_t nvs;
    ESP_ERROR_CHECK(nvs_open("feeder", NVS_READWRITE, &nvs));
    size_t length = sizeof(feeder_key);
    if (nvs_get_str(nvs, "key", feeder_key, &length) != ESP_OK || length != sizeof(feeder_key)) {
        for (int i = 0; i < 4; i++) {
            snprintf(&feeder_key[8 * i], 9, "%08lx", (unsigned long)esp_random());
        }
        ESP_ERROR_CHECK(nvs_set_str(nvs, "key", feeder_key));
        ESP_ERROR_CHECK(nvs_commit(nvs));
    }
    nvs_close(nvs);
}

static void load_number(nvs_handle_t nvs, const char *key, int low, int high, int *value)
{
    int32_t stored;
    if (nvs_get_i32(nvs, key, &stored) == ESP_OK && stored >= low && stored <= high) {
        *value = stored;
    }
}

static void load_text(nvs_handle_t nvs, const char *key, char *value, size_t size)
{
    char stored[101];
    size_t length = sizeof(stored);
    if (nvs_get_str(nvs, key, stored, &length) == ESP_OK && length <= size) {
        strcpy(value, stored);
    }
}

void settings_load(void)
{
    esp_err_t error = nvs_flash_init();
    if (error == ESP_ERR_NVS_NO_FREE_PAGES || error == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        error = nvs_flash_init();
    }
    ESP_ERROR_CHECK(error);
    load_identity();

    nvs_handle_t nvs;
    if (nvs_open("feeder", NVS_READONLY, &nvs) != ESP_OK) {
        return;  // never saved
    }
    int proven = 0;
    load_text(nvs, "ssid", settings.ssid, sizeof(settings.ssid));
    load_text(nvs, "password", settings.password, sizeof(settings.password));
    load_text(nvs, "server", settings.server, sizeof(settings.server));
    load_number(nvs, "night_start", 0, 23, &settings.night_start);
    load_number(nvs, "night_end", 0, 23, &settings.night_end);
    load_number(nvs, "focus", 0, 255, &settings.focus);
    load_number(nvs, "exposure", -5, 5, &settings.exposure);
    load_number(nvs, "shots", 1, MAX_SHOTS, &settings.shots);
    load_number(nvs, "proven", 0, 1, &proven);
    settings.proven = proven;
    nvs_close(nvs);
}

static esp_err_t store(nvs_handle_t nvs)
{
    ESP_RETURN_ON_ERROR(nvs_set_str(nvs, "ssid", settings.ssid), TAG, "ssid");
    ESP_RETURN_ON_ERROR(nvs_set_str(nvs, "password", settings.password), TAG, "password");
    ESP_RETURN_ON_ERROR(nvs_set_str(nvs, "server", settings.server), TAG, "server");
    ESP_RETURN_ON_ERROR(nvs_set_i32(nvs, "night_start", settings.night_start), TAG, "night_start");
    ESP_RETURN_ON_ERROR(nvs_set_i32(nvs, "night_end", settings.night_end), TAG, "night_end");
    ESP_RETURN_ON_ERROR(nvs_set_i32(nvs, "focus", settings.focus), TAG, "focus");
    ESP_RETURN_ON_ERROR(nvs_set_i32(nvs, "exposure", settings.exposure), TAG, "exposure");
    ESP_RETURN_ON_ERROR(nvs_set_i32(nvs, "shots", settings.shots), TAG, "shots");
    ESP_RETURN_ON_ERROR(nvs_set_i32(nvs, "proven", settings.proven), TAG, "proven");
    return nvs_commit(nvs);
}

bool settings_save(void)
{
    nvs_handle_t nvs;
    if (nvs_open("feeder", NVS_READWRITE, &nvs) != ESP_OK) {
        return false;
    }
    const esp_err_t error = store(nvs);
    nvs_close(nvs);
    return error == ESP_OK;
}
