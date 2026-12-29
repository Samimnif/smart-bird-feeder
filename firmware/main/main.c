// Smart bird feeder for the Adafruit MEMENTO.
//
// By day the chip is in light sleep with the camera on standby, so a photo can be taken
// a moment after the PIR sensor sees something. At night everything is off.
#include <stdlib.h>
#include <string.h>

#include "board.h"
#include "camera.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "network.h"
#include "schedule.h"
#include "sdkconfig.h"
#include "settings.h"
#include "setup.h"
#include "update.h"

static const char *TAG = "feeder";

#define QUEUE_SIZE 8                    // photos kept while the server is unreachable
#define RETRY_MS (5 * 60 * 1000)
#define REPORT_MS (CONFIG_FEEDER_REPORT_MINUTES * 60 * 1000LL)
#define LOW_BATTERY_SLEEP_S (3 * 3600)
#define UPDATE_BATTERY_MV 3600          // an update needs some reserve
#define CONFIRM_ATTEMPTS 4
#define NO_BATTERY_MV 2500              // on USB without a battery, or a failed reading

static photo_t queue[QUEUE_SIZE];
static int queued;
static int64_t next_report;             // when to contact the server without a visit
static int64_t no_retry_before;
static bool wifi_worked;                // at the last contact

static int64_t now_ms(void)
{
    return esp_timer_get_time() / 1000;
}

static void drop_oldest(void)
{
    free(queue[0].jpeg);
    memmove(&queue[0], &queue[1], (QUEUE_SIZE - 1) * sizeof(queue[0]));
    queued--;
}

static bool battery_low(int mv)
{
    return mv > NO_BATTERY_MV && mv < CONFIG_FEEDER_LOW_BATTERY_MV && !board_on_computer();
}

// Send waiting photos, or just the battery voltage if there are none
static bool contact_server(void)
{
    const int battery = board_battery_mv();
    ESP_LOGI(TAG, "Battery %d mV, %d photos to send", battery, queued);

    bool ok = false;
    wifi_worked = network_up();
    if (wifi_worked) {
        send_t result = queued ? SEND_OK : network_send_battery(battery);
        while (queued && result != SEND_RETRY) {
            result = network_send_photo(&queue[0], battery);
            if (result != SEND_RETRY) {
                drop_oldest();
            }
        }
        ok = result != SEND_RETRY;
    }
    if (ok) {
        update_confirm();
        if (!settings.proven) {
            settings.proven = true;
            settings_save();
        }
        if (battery < NO_BATTERY_MV || battery >= UPDATE_BATTERY_MV) {
            update_install();
        }
    }
    network_down();

    no_retry_before = ok ? 0 : now_ms() + RETRY_MS;
    next_report = now_ms() + (ok ? REPORT_MS : RETRY_MS);

    if (battery_low(battery)) {
        ESP_LOGW(TAG, "Battery low");
        board_deep_sleep(LOW_BATTERY_SLEEP_S);
    }
    return ok;
}

static void photograph(void)
{
    photo_t photos[MAX_SHOTS];
    const int taken = camera_shoot(photos, settings.shots);
    for (int i = 0; i < taken; i++) {
        if (queued == QUEUE_SIZE) {
            drop_oldest();
        }
        queue[queued++] = photos[i];
    }
    if (queued && now_ms() >= no_retry_before) {
        contact_server();
    }
}

static void sleep_if_night(void)
{
    const int time = network_local_time();
    if (time < 0 || !is_night(time, settings.night_start, settings.night_end)) {
        return;
    }
    if (queued) {
        contact_server();  // last chance, deep sleep clears the queue
    }
    board_deep_sleep(seconds_until(time, settings.night_end));
}

static int64_t time_until_next_task(void)
{
    int64_t wait = next_report - now_ms();
    const int time = network_local_time();
    if (time >= 0 && settings.night_start != settings.night_end) {
        const int64_t night = seconds_until(time, settings.night_start) * 1000LL;
        wait = night < wait ? night : wait;
    }
    return wait > 0 ? wait : 0;
}

// Take a photo, or open the setup if the button is held
static void button(wake_t wake)
{
    if (wake == WAKE_BUTTON_HELD) {
        setup_run(NULL);
    } else if (wake == WAKE_BUTTON) {
        photograph();
    }
}

void app_main(void)
{
    board_init();
    settings_load();
    sleep_if_night();  // the timer of the deep sleep can run a little fast
    const bool setup = board_setup_requested() || !settings.ssid[0];
    if (!setup && battery_low(board_battery_mv())) {
        board_deep_sleep(LOW_BATTERY_SLEEP_S);
    }
    network_init();
    if (camera_init() != ESP_OK) {
        ESP_LOGE(TAG, "Camera not found, trying again with the next photo");
    }
    if (setup) {
        setup_run(NULL);
    }
    for (int i = 1; !contact_server(); i++) {  // also sets the clock
        if (update_unconfirmed()) {
            if (i == CONFIRM_ATTEMPTS) {
                update_undo();
            }
        } else if (settings.proven) {
            break;  // worked before, so it is only unreachable for now
        } else if (i == 2) {
            setup_run(wifi_worked ? "The Wi-Fi works, but the web server did not answer. Check its address."
                                  : "Could not join the Wi-Fi. Check the name and the password.");
        }
        board_sleep(update_unconfirmed() ? 30 * 1000 : 2000, -1);
    }

    for (;;) {
        sleep_if_night();
        const wake_t wake = board_sleep(time_until_next_task(), 1);
        if (wake == WAKE_TIMER) {
            if (now_ms() >= next_report) {
                contact_server();
            }
            continue;
        }
        if (wake == WAKE_PIR) {
            ESP_LOGI(TAG, "Movement");
            photograph();
        }
        button(wake);
        button(board_sleep(CONFIG_FEEDER_COOLDOWN_S * 1000LL, -1));
        // Wait until the sensor is quiet, but photograph a bird that stays again after a minute
        button(board_sleep(60 * 1000, 0));
    }
}
