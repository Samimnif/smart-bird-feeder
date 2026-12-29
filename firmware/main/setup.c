#include "setup.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "board.h"
#include "camera.h"
#include "display.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include "settings.h"

#if !CONFIG_ESP_WIFI_SOFTAP_SUPPORT || !CONFIG_ESP_HTTP_CLIENT_ENABLE_HTTPS
#error "Your sdkconfig is from an older version. Delete firmware/sdkconfig and build again."
#endif

static const char *TAG = "setup";

#define ADDRESS "192.168.4.1"
#define IDLE_LIMIT_MS (10 * 60 * 1000)
#define MAX_NETWORKS 15

static const char *problem_text;
static char networks[MAX_NETWORKS][33];
static int network_count;
static volatile int64_t last_request_ms;
static SemaphoreHandle_t saved;

static int64_t now_ms(void)
{
    return esp_timer_get_time() / 1000;
}

// ---- Page ----

static const char PAGE_HEAD[] =
    "<!doctype html><html lang=en><meta charset=utf-8>"
    "<meta name=viewport content='width=device-width,initial-scale=1'><title>Feeder setup</title>"
    "<style>:root{color-scheme:light dark}body{font:1rem/1.5 system-ui,sans-serif;max-width:30rem;margin:auto;padding:1rem}"
    "label{display:block;margin:.8rem 0}input,button{font:inherit;width:100%;box-sizing:border-box;padding:.5rem;margin-top:.2rem}"
    "input[type=range]{padding:0}img{width:100%;min-height:8rem;background:#8883}fieldset{margin:1rem 0;border:1px solid #8888;border-radius:.4rem}"
    ".two{display:flex;gap:1rem}.two label{flex:1}.problem{padding:.6rem;border:2px solid #c33;border-radius:.4rem}</style>"
    "<h1>Feeder setup</h1>";

static const char PAGE_SCRIPT[] =
    "<script>const f=document.forms[0],i=document.getElementById('photo'),b=document.getElementById('shoot');"
    "b.onclick=()=>{b.disabled=true;b.textContent='Taking photo...';"
    "i.src='/photo.jpg?focus='+f.focus.value+'&exposure='+f.exposure.value+'&t='+Date.now()};"
    "i.onload=i.onerror=e=>{b.disabled=false;b.textContent=e.type=='load'?'Take another photo':'No photo. Try again'}</script>";

static void send_html(httpd_req_t *request, const char *html)
{
    if (html[0]) {  // an empty chunk would end the page
        httpd_resp_sendstr_chunk(request, html);
    }
}

static void send_escaped(httpd_req_t *request, const char *text)
{
    char html[128];
    size_t length = 0;
    for (; *text; text++) {
        if (length > sizeof(html) - 8) {
            send_html(request, html);
            length = 0;
        }
        length += snprintf(html + length, sizeof(html) - length,
                           strchr("<>&'\"", *text) ? "&#%d;" : "%c", *text);
    }
    if (length) {
        send_html(request, html);
    }
}

static void send_number(httpd_req_t *request, const char *label, const char *name, const char *type,
                        int low, int high, int value)
{
    char html[200];
    snprintf(html, sizeof(html), "<label>%s<input type=%s name=%s min=%d max=%d value=%d required></label>",
             label, type, name, low, high, value);
    send_html(request, html);
}

static esp_err_t on_page(httpd_req_t *request)
{
    last_request_ms = now_ms();
    httpd_resp_set_type(request, "text/html");
    httpd_resp_set_hdr(request, "Cache-Control", "no-store");
    send_html(request, PAGE_HEAD);
    if (problem_text) {
        send_html(request, "<p class=problem role=alert>");
        send_escaped(request, problem_text);
        send_html(request, "</p>");
    }
    send_html(request, "<form method=post action=/save><fieldset><legend>Connection</legend>"
        "<label>Home Wi-Fi (2.4 GHz)<input name=ssid list=networks maxlength=32 required autocapitalize=none value='");
    send_escaped(request, settings.ssid);
    send_html(request, "'></label><datalist id=networks>");
    for (int i = 0; i < network_count; i++) {
        send_html(request, "<option value='");
        send_escaped(request, networks[i]);
        send_html(request, "'>");
    }
    send_html(request, "</datalist><label>Wi-Fi password<input name=password type=password maxlength=64 autocomplete=off placeholder='");
    send_html(request, settings.password[0] ? "Leave empty to keep the saved one" : "");
    send_html(request, "'></label><label>Web server address<input name=server type=url maxlength=100 required value='");
    send_escaped(request, settings.server);
    send_html(request, "'></label></fieldset><fieldset><legend>Camera</legend>"
        "<img id=photo alt='Test photo'><button type=button id=shoot>Take a test photo</button>");
    send_number(request, "Focus (right is closer)", "focus", "range", 0, 255, settings.focus);
    send_number(request, "Brightness", "exposure", "range", -5, 5, settings.exposure);
    send_number(request, "Photos per visit", "shots", "number", 1, MAX_SHOTS, settings.shots);
    send_html(request, "</fieldset><fieldset><legend>Night (same hour twice: stay on)</legend><div class=two>");
    send_number(request, "Sleep from", "night_start", "number", 0, 23, settings.night_start);
    send_number(request, "Wake at", "night_end", "number", 0, 23, settings.night_end);
    send_html(request, "</div></fieldset><button>Save and start</button></form>");
    send_html(request, PAGE_SCRIPT);
    return httpd_resp_sendstr_chunk(request, NULL);
}

// ---- Form values ----

static int hex(char c)
{
    return isdigit((unsigned char)c) ? c - '0' : (tolower((unsigned char)c) - 'a' + 10);
}

// Find a field in "a=1&b=2" and decode it. False if it is missing or too long.
static bool form_text(const char *form, const char *name, char *value, size_t size)
{
    const size_t name_length = strlen(name);
    const char *field = form;
    while (strncmp(field, name, name_length) != 0 || field[name_length] != '=') {
        field = strchr(field, '&');
        if (!field) {
            return false;
        }
        field++;
    }
    size_t length = 0;
    for (const char *c = field + name_length + 1; *c && *c != '&'; c++) {
        if (length + 1 >= size) {
            return false;
        }
        if (*c == '%' && isxdigit((unsigned char)c[1]) && isxdigit((unsigned char)c[2])) {
            value[length] = hex(c[1]) << 4 | hex(c[2]);
            c += 2;
        } else {
            value[length] = *c == '+' ? ' ' : *c;
        }
        if (value[length++] == 0) {
            return false;
        }
    }
    value[length] = 0;
    return true;
}

static bool form_number(const char *form, const char *name, int low, int high, int *value)
{
    char text[8], *end;
    if (!form_text(form, name, text, sizeof(text)) || !text[0]) {
        return false;
    }
    const long number = strtol(text, &end, 10);
    if (*end || number < low || number > high) {
        return false;
    }
    *value = number;
    return true;
}

// Returns what is wrong, or NULL after copying everything to `result`
static const char *read_form(const char *form, settings_t *result)
{
    settings_t new = *result;
    char password[sizeof(new.password)];
    if (!form_text(form, "ssid", new.ssid, sizeof(new.ssid)) || !new.ssid[0]) {
        return "Enter the name of your Wi-Fi.";
    }
    if (!form_text(form, "password", password, sizeof(password))) {
        return "The Wi-Fi password is too long.";
    }
    if (password[0] || strcmp(new.ssid, result->ssid) != 0) {
        if (password[0] && strlen(password) < 8) {
            return "A Wi-Fi password has at least 8 characters.";
        }
        strcpy(new.password, password);
    }
    if (!form_text(form, "server", new.server, sizeof(new.server))
            || (strncmp(new.server, "http://", 7) != 0 && strncmp(new.server, "https://", 8) != 0)
            || strlen(new.server) < 10) {
        return "The web server address must start with http:// or https://";
    }
    for (size_t end = strlen(new.server); new.server[end - 1] == '/'; end--) {
        new.server[end - 1] = 0;
    }
    if (!form_number(form, "focus", 0, 255, &new.focus)
            || !form_number(form, "exposure", -5, 5, &new.exposure)
            || !form_number(form, "shots", 1, MAX_SHOTS, &new.shots)
            || !form_number(form, "night_start", 0, 23, &new.night_start)
            || !form_number(form, "night_end", 0, 23, &new.night_end)) {
        return "One of the numbers is not valid.";
    }
    new.proven = false;
    *result = new;
    return NULL;
}

static esp_err_t on_save(httpd_req_t *request)
{
    last_request_ms = now_ms();
    char form[1024];
    size_t length = 0;
    if (request->content_len >= sizeof(form)) {
        return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "Too long");
    }
    while (length < request->content_len) {
        const int received = httpd_req_recv(request, form + length, request->content_len - length);
        if (received <= 0) {
            return ESP_FAIL;
        }
        length += received;
    }
    form[length] = 0;

    problem_text = read_form(form, &settings);
    if (!problem_text && !settings_save()) {
        problem_text = "The settings could not be saved.";
    }
    if (problem_text) {
        return on_page(request);
    }
    httpd_resp_set_type(request, "text/html");
    send_html(request, PAGE_HEAD);
    send_html(request, "<p>Saved. The feeder now connects to your Wi-Fi.</p>"
        "<p>If that does not work, its screen turns on again with this setup.</p>");
    httpd_resp_sendstr_chunk(request, NULL);
    xSemaphoreGive(saved);
    return ESP_OK;
}

static esp_err_t on_photo(httpd_req_t *request)
{
    last_request_ms = now_ms();
    char query[64];
    if (httpd_req_get_url_query_str(request, query, sizeof(query)) == ESP_OK) {
        // Used right away, but only stored with the rest of the form
        form_number(query, "focus", 0, 255, &settings.focus);
        form_number(query, "exposure", -5, 5, &settings.exposure);
    }
    photo_t photo;
    if (camera_shoot(&photo, 1) != 1) {
        return httpd_resp_send_err(request, HTTPD_500_INTERNAL_SERVER_ERROR, "No photo");
    }
    httpd_resp_set_type(request, "image/jpeg");
    httpd_resp_set_hdr(request, "Cache-Control", "no-store");
    const esp_err_t error = httpd_resp_send(request, (const char *)photo.jpeg, photo.size);
    free(photo.jpeg);
    return error;
}

// Phones look for a known page to see if they are online. Sending them here opens the setup.
static esp_err_t on_other(httpd_req_t *request, httpd_err_code_t error)
{
    httpd_resp_set_status(request, "302 Found");
    httpd_resp_set_hdr(request, "Location", "http://" ADDRESS "/");
    return httpd_resp_sendstr(request, "Feeder setup");
}

// ---- Network ----

// Answers every name with our own address, for the same reason
static void dns_task(void *arg)
{
    const int sock = socket(AF_INET, SOCK_DGRAM, 0);
    const struct sockaddr_in local = {
        .sin_family = AF_INET, .sin_port = htons(53), .sin_addr.s_addr = htonl(INADDR_ANY)};
    if (sock < 0 || bind(sock, (const struct sockaddr *)&local, sizeof(local)) != 0) {
        ESP_LOGW(TAG, "No DNS, open http://" ADDRESS " by hand");
        vTaskDelete(NULL);
    }
    static const uint8_t answer[] = {
        0xC0, 12, 0, 1, 0, 1, 0, 0, 0, 0, 0, 4, 192, 168, 4, 1};  // name from the question, A, IN
    for (;;) {
        uint8_t packet[256 + sizeof(answer)];
        struct sockaddr_in from;
        socklen_t from_size = sizeof(from);
        const int size = recvfrom(sock, packet, 256, 0, (struct sockaddr *)&from, &from_size);
        // Only plain queries with one question
        if (size < 17 || (packet[2] & 0xF8) || packet[4] || packet[5] != 1) {
            continue;
        }
        int end = 12;
        while (end < size && packet[end]) {
            end += packet[end] + 1;
        }
        end += 5;  // end of the name, type and class
        if (end > size) {
            continue;
        }
        const bool wants_address = packet[end - 4] == 0 && packet[end - 3] == 1;
        packet[2] = 0x84;
        packet[3] = 0;
        memset(&packet[6], 0, 6);
        packet[7] = wants_address;
        if (wants_address) {
            memcpy(&packet[end], answer, sizeof(answer));
            end += sizeof(answer);
        }
        sendto(sock, packet, end, 0, (struct sockaddr *)&from, from_size);
    }
}

static void find_networks(void)
{
    wifi_ap_record_t found[MAX_NETWORKS];
    uint16_t count = MAX_NETWORKS;
    esp_wifi_disconnect();
    if (esp_wifi_scan_start(NULL, true) != ESP_OK || esp_wifi_scan_get_ap_records(&count, found) != ESP_OK) {
        return;
    }
    for (int i = 0; i < count; i++) {
        bool known = !found[i].ssid[0];
        for (int j = 0; j < network_count; j++) {
            known |= strcmp(networks[j], (const char *)found[i].ssid) == 0;
        }
        if (!known) {
            strlcpy(networks[network_count++], (const char *)found[i].ssid, sizeof(networks[0]));
        }
    }
}

static void open_network(char *name, size_t name_size, char *password, size_t password_size)
{
    uint8_t mac[6];
    ESP_ERROR_CHECK(esp_read_mac(mac, ESP_MAC_WIFI_STA));
    snprintf(name, name_size, "Feeder-%02X%02X", mac[4], mac[5]);
    snprintf(password, password_size, "%08lu", (unsigned long)(esp_random() % 100000000));

    wifi_config_t config = {
        .ap = {.max_connection = 2, .authmode = WIFI_AUTH_WPA2_PSK, .channel = 1},
    };
    strlcpy((char *)config.ap.ssid, name, sizeof(config.ap.ssid));
    strlcpy((char *)config.ap.password, password, sizeof(config.ap.password));
    esp_netif_create_default_wifi_ap();
    esp_wifi_stop();
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &config));
    ESP_ERROR_CHECK(esp_wifi_start());
}

static void start_server(void)
{
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.stack_size = 8192;
    config.lru_purge_enable = true;
    httpd_handle_t server;
    ESP_ERROR_CHECK(httpd_start(&server, &config));
    static const httpd_uri_t pages[] = {
        {.uri = "/", .method = HTTP_GET, .handler = on_page},
        {.uri = "/save", .method = HTTP_POST, .handler = on_save},
        {.uri = "/photo.jpg", .method = HTTP_GET, .handler = on_photo},
    };
    for (size_t i = 0; i < sizeof(pages) / sizeof(pages[0]); i++) {
        ESP_ERROR_CHECK(httpd_register_uri_handler(server, &pages[i]));
    }
    ESP_ERROR_CHECK(httpd_register_err_handler(server, HTTPD_404_NOT_FOUND, on_other));
}

void setup_run(const char *problem)
{
    char name[16], password[12];
    problem_text = problem;
    saved = xSemaphoreCreateBinary();
    display_message("Starting", "setup...");

    esp_wifi_stop();
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    if (esp_wifi_start() == ESP_OK) {
        find_networks();
    }
    open_network(name, sizeof(name), password, sizeof(password));
    start_server();
    xTaskCreate(dns_task, "dns", 4096, NULL, 5, NULL);

    ESP_LOGI(TAG, "Join Wi-Fi \"%s\" with password %s, then open http://" ADDRESS, name, password);
    if (!display_setup(problem ? "Try again" : "Scan to set up", name, password, ADDRESS)) {
        ESP_LOGW(TAG, "The screen does not work, use the details above");
    }

    last_request_ms = now_ms();
    while (!xSemaphoreTake(saved, pdMS_TO_TICKS(1000))) {
        if (now_ms() - last_request_ms > IDLE_LIMIT_MS) {
            // Save the battery. The reset button starts the feeder again.
            ESP_LOGW(TAG, "Nobody here");
            board_deep_sleep(settings.ssid[0] ? 3600 : 12 * 3600);
        }
    }
    display_message("Saved", "Connecting...");
    vTaskDelay(pdMS_TO_TICKS(1500));  // let the page arrive
    esp_restart();
}
