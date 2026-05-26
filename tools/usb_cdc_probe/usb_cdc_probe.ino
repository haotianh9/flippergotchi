#include <Arduino.h>

uint32_t last_heartbeat = 0;
uint32_t boot_wait_start = 0;

void setup() {
  Serial.begin(115200);

  boot_wait_start = millis();
  while (!Serial && (millis() - boot_wait_start) < 3000) {
    delay(10);
  }

  Serial.println();
  Serial.println("USB_CDC_PROBE READY");
  Serial.println("TYPE: ping");
}

void loop() {
  if ((millis() - last_heartbeat) > 1000) {
    last_heartbeat = millis();
    Serial.print("HEARTBEAT ");
    Serial.println(last_heartbeat);
  }

  while (Serial.available() > 0) {
    String input = Serial.readStringUntil('\n');
    input.trim();
    if (input.length() == 0) {
      continue;
    }

    Serial.print("ECHO ");
    Serial.println(input);
  }

  delay(10);
}
