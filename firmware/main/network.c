#include "network.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/time.h>

#include "esp_attr.h"
#include "esp_crt_bundle.h"
#include "esp_event.h"
#include "esp_http_client.h"
#include "esp_https_ota.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "settings.h"
#include "update.h"

static const char *TAG = "network";

#define CONNECTED BIT0
#define FAILED    BIT1
#define CONNECT_TIMEOUT_MS 8000
#define SESSION_LIMIT_S 45  // a bad connection must not drain the battery
#define DOWNLOAD_LIMIT_S 180

static EventGroupHandle_t events;
static esp_http_client_handle_t client;
static esp_timer_handle_t session_timer;
static bool joining;  // not during setup, which only looks for networks
static char offered_firmware[FIRMWARE_ID_SIZE];

// Kept in deep sleep. The system clock runs on local time, so no time zone is needed.
static RTC_DATA_ATTR bool clock_set;
static RTC_DATA_ATTR bool access_point_known;
static RTC_DATA_ATTR uint8_t bssid[6];
static RTC_DATA_ATTR uint8_t channel;

static void end_session(void *arg)
{
    ESP_LOGW(TAG, "Taking too long, disconnecting");
    esp_wifi_disconnect();  // a transfer in progress then times out
}

static void on_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        if (joining) {
            esp_wifi_connect();
        }
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(events, CONNECTED);
        xEventGroupSetBits(events, FAILED);
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(events, CONNECTED);
    }
}

void network_init(void)
{
    events = xEventGroupCreate();
    const esp_timer_create_args_t limit = {.callback = end_session, .name = "session"};
    ESP_ERROR_CHECK(esp_timer_create(&limit, &session_timer));
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

    const wifi_init_config_t config = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&config));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_event, NULL));
}

static bool join_wifi(void)
{
    wifi_config_t config = {0};
    strncpy((char *)config.sta.ssid, settings.ssid, sizeof(config.sta.ssid));
    strncpy((char *)config.sta.password, settings.password, sizeof(config.sta.password));
    if (access_point_known) {  // skip the scan
        config.sta.bssid_set = true;
        memcpy(config.sta.bssid, bssid, sizeof(bssid));
        config.sta.channel = channel;
    } else {
        config.sta.scan_method = WIFI_ALL_CHANNEL_SCAN;  // pick the strongest access point
    }

    xEventGroupClearBits(events, CONNECTED | FAILED);
    joining = true;
    if (esp_wifi_set_config(WIFI_IF_STA, &config) != ESP_OK || esp_wifi_start() != ESP_OK) {
        return false;
    }
    esp_wifi_set_ps(WIFI_PS_NONE);  // finish quickly, then turn it off completely
    const EventBits_t bits = xEventGroupWaitBits(events, CONNECTED | FAILED, pdFALSE, pdFALSE,
                                                 pdMS_TO_TICKS(CONNECT_TIMEOUT_MS));
    return bits & CONNECTED;
}

bool network_up(void)
{
    const int64_t start = esp_timer_get_time();
    esp_timer_start_once(session_timer, SESSION_LIMIT_S * 1000000ULL);
    bool connected = join_wifi();
    if (!connected && access_point_known) {
        // The router may have changed channel, so search again
        access_point_known = false;
        esp_wifi_stop();
        connected = join_wifi();
    }
    if (!connected) {
        ESP_LOGW(TAG, "No Wi-Fi connection");
        return false;
    }
    wifi_ap_record_t ap;
    if (esp_wifi_sta_get_ap_info(&ap) == ESP_OK) {
        memcpy(bssid, ap.bssid, sizeof(bssid));
        channel = ap.primary;
        access_point_known = true;
        ESP_LOGI(TAG, "Connected in %lld ms, signal %d dBm",
                 (long long)(esp_timer_get_time() - start) / 1000, ap.rssi);
    }
    return true;
}

void network_down(void)
{
    esp_timer_stop(session_timer);
    joining = false;
    if (client) {
        esp_http_client_cleanup(client);
        client = NULL;
    }
    esp_wifi_stop();
}

static esp_err_t on_http(esp_http_client_event_t *event)
{
    if (event->event_id != HTTP_EVENT_ON_HEADER) {
        return ESP_OK;
    }
    if (strcasecmp(event->header_key, "X-Firmware") == 0) {
        strlcpy(offered_firmware, event->header_value, sizeof(offered_firmware));
    } else if (strcasecmp(event->header_key, "X-Local-Time") == 0) {
        const struct timeval now = {.tv_sec = strtoll(event->header_value, NULL, 10)};
        if (now.tv_sec > 1700000000) {
            settimeofday(&now, NULL);
            clock_set = true;
        }
    }
    return ESP_OK;
}

static void identify(esp_http_client_handle_t request)
{
    esp_http_client_set_header(request, "X-Feeder-Id", feeder_id);
    esp_http_client_set_header(request, "X-Feeder-Key", feeder_key);
    esp_http_client_set_header(request, "X-Firmware-Running", update_running_id());
    esp_http_client_set_header(request, "X-Firmware-Version", update_running_version());
    if (update_failed_id()[0]) {
        esp_http_client_set_header(request, "X-Firmware-Failed", update_failed_id());
    }
}

static esp_err_t prepare_download(esp_http_client_handle_t request)
{
    identify(request);
    return ESP_OK;
}

static send_t post(const char *path, const char *type, const void *body, size_t size,
                   int battery_mv, int64_t age_ms)
{
    char url[160], number[24];
    snprintf(url, sizeof(url), "%s%s", settings.server, path);
    if (!client) {  // one connection for all photos
        const esp_http_client_config_t config = {
            .url = url,
            .method = HTTP_METHOD_POST,
            .timeout_ms = 8000,
            .event_handler = on_http,
            .buffer_size_tx = 1024,
            .crt_bundle_attach = esp_crt_bundle_attach,  // for https addresses
            .keep_alive_enable = true,
        };
        client = esp_http_client_init(&config);
        if (!client) {
            return SEND_RETRY;
        }
    }
    esp_http_client_set_url(client, url);
    esp_http_client_set_header(client, "Content-Type", type);
    snprintf(number, sizeof(number), "%d.%03d", battery_mv / 1000, battery_mv % 1000);
    esp_http_client_set_header(client, "X-Battery-Voltage", number);
    snprintf(number, sizeof(number), "%lld", (long long)age_ms);
    esp_http_client_set_header(client, "X-Photo-Age-Ms", number);
    identify(client);
    esp_http_client_set_post_field(client, body, size);
    offered_firmware[0] = 0;

    const esp_err_t error = esp_http_client_perform(client);
    const int status = esp_http_client_get_status_code(client);
    if (error != ESP_OK) {
        ESP_LOGW(TAG, "%s: %s", path, esp_err_to_name(error));
        esp_http_client_cleanup(client);
        client = NULL;
        return SEND_RETRY;
    }
    ESP_LOGI(TAG, "%s: %u bytes, status %d", path, (unsigned)size, status);
    if (status >= 200 && status < 300) {
        return SEND_OK;
    }
    return status >= 400 && status < 500 ? SEND_REFUSED : SEND_RETRY;
}

send_t network_send_photo(const photo_t *photo, int battery_mv)
{
    const int64_t age_ms = (esp_timer_get_time() - photo->taken_us) / 1000;
    return post("/upload", "image/jpeg", photo->jpeg, photo->size, battery_mv, age_ms);
}

send_t network_send_battery(int battery_mv)
{
    char json[40];
    const int size = snprintf(json, sizeof(json), "{\"voltage\": %d.%03d}",
                              battery_mv / 1000, battery_mv % 1000);
    return post("/upload_voltage", "application/json", json, size, battery_mv, 0);
}

const char *network_offered_firmware(void)
{
    return offered_firmware;
}

bool network_download_firmware(void)
{
    esp_timer_stop(session_timer);
    esp_timer_start_once(session_timer, DOWNLOAD_LIMIT_S * 1000000ULL);
    char url[160];
    snprintf(url, sizeof(url), "%s/firmware.bin", settings.server);
    const esp_http_client_config_t http = {
        .url = url,
        .timeout_ms = 8000,
        .buffer_size_tx = 1024,
        .crt_bundle_attach = esp_crt_bundle_attach,
        .keep_alive_enable = true,
    };
    const esp_https_ota_config_t config = {.http_config = &http, .http_client_init_cb = prepare_download};
    const esp_err_t error = esp_https_ota(&config);  // checks the file before using it
    if (error != ESP_OK) {
        ESP_LOGW(TAG, "Firmware download: %s", esp_err_to_name(error));
    }
    return error == ESP_OK;
}

int network_local_time(void)
{
    struct timeval now;
    gettimeofday(&now, NULL);
    return clock_set ? now.tv_sec % 86400 : -1;
}
