/*
 * FlipperGotchi synthetic UART stress source (Issue #1, P0).
 *
 * ESP32-S2 sketch that emits deterministic numbered + checksummed ASCII frames
 * on the same UART used by the Flipper GPIO connection. It performs NO Wi-Fi
 * activity: it is a link/transport stress source only.
 *
 * Frame:  FGSTRESS,<seq>,<len>,<checksum>,<payload>\n
 * Header: FGSTRESS_START,<rate_bytes_per_s>,<payload_len>,<duration_ms>\n
 * Footer: FGSTRESS_END,<sent>,<elapsed_us>\n
 *
 * Payload byte i of frame n is 'a' + ((i + n) % 26); checksum is the sum of
 * payload bytes modulo 65521. analysis/verify_uart_stress.py can reconcile sent
 * and received sequences from an exported raw UART log.
 *
 * Build/flash for the Flipper dev board (native USB for flashing, GPIO UART for
 * traffic) with the same profile as the validated Marauder image:
 *   arduino-cli compile --fqbn esp32:esp32:esp32s2:CDCOnBoot=default,UploadMode=cdc \
 *     --build-property "-DMARAUDER_FLIPPER" firmware/esp32_firmware/uart_stress
 * Change the three constants below between runs to cover the test matrix.
 */

#include <Arduino.h>

/* Test matrix knobs: 2000/5000/8000/10000 bytes/s and 256/1024/4096 payloads. */
static const uint32_t TARGET_BYTES_PER_S = 5000;
static const uint32_t PAYLOAD_LEN = 1024;
static const uint32_t DURATION_MS = 60000;
static const uint32_t BAUD = 115200;

static uint32_t checksum(const char* buf, uint32_t len) {
    uint32_t sum = 0;
    for(uint32_t i = 0; i < len; i++) sum += (uint8_t)buf[i];
    return sum % 65521U;
}

static void emit_frame(uint32_t seq) {
    char payload[4096];
    uint32_t len = PAYLOAD_LEN > sizeof(payload) ? sizeof(payload) : PAYLOAD_LEN;
    for(uint32_t i = 0; i < len; i++) payload[i] = (char)('a' + ((i + seq) % 26U));

    Serial.print(F("FGSTRESS,"));
    Serial.print(seq);
    Serial.print(',');
    Serial.print(len);
    Serial.print(',');
    Serial.print(checksum(payload, len));
    Serial.print(',');
    Serial.write(payload, len);
    Serial.write('\n');
}

void setup() {
    Serial.begin(BAUD);
    Serial.println("FGSTRESS_BEGIN synthetic-link-only");
}

void loop() {
    static bool started = false;
    static uint32_t seq = 1;
    static uint32_t sent = 0;
    static uint32_t start_us = 0;

    if(!started) {
        started = true;
        start_us = micros();
        Serial.print(F("FGSTRESS_START,"));
        Serial.print(TARGET_BYTES_PER_S);
        Serial.print(',');
        Serial.print(PAYLOAD_LEN);
        Serial.print(',');
        Serial.println(DURATION_MS);
    }

    uint32_t frame_bytes = PAYLOAD_LEN + 48U; /* header + checksum + newline */
    uint32_t frame_interval_us = frame_bytes * 1000000UL / TARGET_BYTES_PER_S;
    if(micros() - start_us >= DURATION_MS * 1000UL) {
        Serial.print(F("FGSTRESS_END,"));
        Serial.print(sent);
        Serial.print(',');
        Serial.println(micros() - start_us);
        while(true) delay(1000);
    }

    static uint32_t next_at_us = 0;
    if(next_at_us == 0 || (int32_t)(next_at_us - micros()) <= 0) {
        next_at_us = micros() + frame_interval_us;
        emit_frame(seq++);
        sent++;
    }
}
