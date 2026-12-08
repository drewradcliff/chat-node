# No REQUIRES list: the "main" component then sees every IDF component plus the
# managed components declared in idf_component.yml (esp_websocket_client,
# led_strip, esp-sr). The touch pad uses the legacy driver in the "driver"
# component (driver/touch_pad.h), which ESP-IDF v5.3 still provides for the S3.
idf_component_register(
    SRCS
        "main.c"
        "app_state.c"
        "conversation.c"
        "audio_in.c"
        "audio_out.c"
        "aec_ref.c"
        "front_end.c"
        "pcm_capture.c"
        "net.c"
        "ws_client.c"
        "protocol.c"
        "touch.c"
        "led.c"
        "storage.c"
        "console_cmds.c"
    INCLUDE_DIRS ".")
