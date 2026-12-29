#include "update.h"

#include <string.h>

#include "esp_app_desc.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "network.h"

static const char *TAG = "update";

bool update_unconfirmed(void)
{
    esp_ota_img_states_t state;
    return esp_ota_get_state_partition(esp_ota_get_running_partition(), &state) == ESP_OK
           && state == ESP_OTA_IMG_PENDING_VERIFY;
}

void update_confirm(void)
{
    if (update_unconfirmed()) {
        ESP_LOGI(TAG, "New version works");
        esp_ota_mark_app_valid_cancel_rollback();
    }
}

void update_undo(void)
{
    ESP_LOGE(TAG, "New version cannot reach the server, going back");
    esp_ota_mark_app_invalid_rollback_and_reboot();
}

static void to_hex(const uint8_t *hash, char id[FIRMWARE_ID_SIZE])
{
    static const char digits[] = "0123456789abcdef";
    for (int i = 0; i < FIRMWARE_ID_SIZE / 2; i++) {
        id[2 * i] = digits[hash[i] >> 4];
        id[2 * i + 1] = digits[hash[i] & 15];
    }
    id[FIRMWARE_ID_SIZE - 1] = 0;
}

const char *update_running_id(void)
{
    static char id[FIRMWARE_ID_SIZE];
    if (!id[0]) {
        to_hex(esp_app_get_description()->app_elf_sha256, id);
    }
    return id;
}

const char *update_running_version(void)
{
    return esp_app_get_description()->version;
}

const char *update_failed_id(void)
{
    static char id[FIRMWARE_ID_SIZE];
    esp_app_desc_t failed;
    const esp_partition_t *partition = esp_ota_get_last_invalid_partition();
    if (partition && esp_ota_get_partition_description(partition, &failed) == ESP_OK) {
        to_hex(failed.app_elf_sha256, id);
    } else {
        id[0] = 0;
    }
    return id;
}

void update_install(void)
{
    const char *offered = network_offered_firmware();
    // Do not install a version again that had to be undone
    if (!offered[0] || strcmp(offered, update_running_id()) == 0 || strcmp(offered, update_failed_id()) == 0) {
        return;
    }
    ESP_LOGI(TAG, "Installing %s", offered);
    if (network_download_firmware()) {
        ESP_LOGI(TAG, "Installed, restarting");
        esp_restart();
    }
}
