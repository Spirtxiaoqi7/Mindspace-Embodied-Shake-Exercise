// Optional, for the XIAO ESP32C3 R1 only. Native USB CDC, no IMU pins used.
// 46-byte little-endian packet, 200 complete scans/s target, CRC-16/CCITT-FALSE.
#include <Arduino.h>
#include "soc/soc.h"
#include "soc/gpio_reg.h"

#if !CONFIG_IDF_TARGET_ESP32C3
#error Select the Seeed XIAO ESP32C3
#endif
static_assert(D2==4 && D3==5 && D4==6 && D10==10 && D5==7, "Wrong R1 pin map");
static constexpr uint8_t selectPads[4] = {D3,D4,D10,D5};
static constexpr uint32_t mask = (1u<<D3)|(1u<<D4)|(1u<<D10)|(1u<<D5);
static constexpr uint32_t frameUs=5000, settleUs=100;
static uint32_t selectors[16]={};
static uint32_t nextStart, sequenceNumber;

struct __attribute__((packed)) Packet {
  uint8_t header[4];
  uint32_t sequence;
  uint32_t tick;
  uint16_t adc[16];
  uint16_t crc;
};
static_assert(sizeof(Packet)==46, "wire format mismatch");

static uint16_t crc16(const uint8_t *p,size_t n) {
  uint16_t crc=0xffff;
  while (n--) {
    crc^=uint16_t(*p++)<<8;
    for (unsigned j=0;j<8;++j)
      crc=(crc&0x8000)?(crc<<1)^0x1021:crc<<1;
  }
  return crc;
}

void setup() {
  Serial.begin(115200);
  for (auto pad: selectPads) { pinMode(pad, OUTPUT); digitalWrite(pad, LOW); }
  for (unsigned i=0;i<16;++i)
    for (unsigned j=0;j<4;++j)
      if (i & (1u<<j)) selectors[i]|=1u<<selectPads[j];
  analogReadResolution(12);
  analogSetPinAttenuation(D2,ADC_11db);
  (void)analogRead(D2);
  nextStart=micros();
}

void loop() {
  int32_t left=int32_t(nextStart-micros());
  if (left>1500) {delay(1);return;}
  if (left>0) delayMicroseconds(left);
  Packet packet{{'H','1','6',1},sequenceNumber++,micros(),{},0};
  // This sketch is the only GPIO output writer. Set all 4 address bits
  // together, leaving non-selector bits unchanged (incl. GPIO7 = S3).
  for (unsigned i=0;i<16;++i) {
    REG_WRITE(GPIO_OUT_REG,(REG_READ(GPIO_OUT_REG)&~mask)|selectors[i]);
    delayMicroseconds(settleUs);
    (void)analogRead(D2);           // discard the first conversion after switching
    packet.adc[i]=analogRead(D2);
  }
  auto bytes=reinterpret_cast<uint8_t*>(&packet);
  packet.crc=crc16(bytes,sizeof(packet)-2);
  if (Serial) Serial.write(bytes,sizeof(packet));
  nextStart+=frameUs;
  if (int32_t(micros()-nextStart)>0) {
    nextStart=micros();            // no burst catch-up with stale conversions
    delay(1);
  }
}
