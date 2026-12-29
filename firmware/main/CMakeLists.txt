idf_component_register(
    SRCS "main.c" "board.c" "camera.c" "network.c" "update.c" "settings.c" "display.c" "setup.c"
    PRIV_REQUIRES esp_driver_gpio esp_driver_i2c esp_driver_usb_serial_jtag esp_adc esp_timer esp_wifi esp_netif
                  esp_event esp_http_client esp_https_ota app_update esp_app_format nvs_flash esp_psram mbedtls esp_lcd esp_driver_spi
                  esp_http_server lwip esp32-camera qrcode)
