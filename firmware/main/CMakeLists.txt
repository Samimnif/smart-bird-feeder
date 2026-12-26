idf_component_register(
    SRCS "main.c" "board.c" "camera.c" "network.c"
    PRIV_REQUIRES esp_driver_gpio esp_driver_i2c esp_adc esp_timer esp_wifi esp_netif
                  esp_event esp_http_client nvs_flash esp_psram esp32-camera)
