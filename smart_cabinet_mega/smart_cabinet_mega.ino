// Smart Cabinet - Arduino Mega 2560
// Gửi lên Pi:
//   "S1=1,S2=0,...,S30=1"   trạng thái 30 ô (1 = có thiết bị)
//   "DOOR=OPEN" / "DOOR=CLOSED"   trạng thái cửa ĐÃ LỌC NHIỄU (cả 2 reed đóng = CLOSED)
//   "RELAY=ON" / "RELAY=OFF"      xác nhận khóa mở / đóng lại
// Nhận từ Pi:
//   "OPEN"    mở khóa
//   "CLOSED"  cửa đã đóng (Pi đọc reed trên GPIO) -> khóa lại ngay nếu đang mở khóa
//   "STATUS"  gửi lại toàn bộ trạng thái

const int RELAY_PIN = 2;
const int DOOR1_PIN = 3;
const int DOOR2_PIN = 4;

const int SENSOR_PINS[30] = {
   5,  6,  7,  8,  9, 10, 11, 12,
  13, 14, 15, 16, 17, 18, 19, 20, 21, 22,
  23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34
};
const int SENSOR_COUNT = 30;

const unsigned long DOOR_DEBOUNCE_MS   = 150;    // reed phải giữ nguyên 150 ms mới tính
const unsigned long UNLOCK_TIMEOUT_MS  = 10000;  // mở khóa mà 10 s không ai mở cửa -> khóa lại
const unsigned long RELAY_MAX_ON_MS    = 120000; // bảo vệ cuộn solenoid: tối đa 2 phút

int  previousState[SENSOR_COUNT];

bool relayOn = false;
unsigned long relayStartTime = 0;
bool doorOpenedSinceUnlock = false;

bool doorClosedStable;          // trạng thái cửa đã lọc nhiễu
bool doorClosedRaw;
unsigned long doorRawChangedAt = 0;

char cmdBuf[32];
byte cmdLen = 0;

bool readDoorClosedRaw() {
  return digitalRead(DOOR1_PIN) == LOW && digitalRead(DOOR2_PIN) == LOW;
}

void sendSensorStatus() {
  for (int i = 0; i < SENSOR_COUNT; i++) {
    Serial.print("S");
    Serial.print(i + 1);
    Serial.print("=");
    Serial.print(previousState[i] == LOW ? 1 : 0);
    if (i < SENSOR_COUNT - 1) Serial.print(",");
  }
  Serial.println();
}

void sendDoorStatus() {
  Serial.println(doorClosedStable ? "DOOR=CLOSED" : "DOOR=OPEN");
}

void setRelay(bool on) {
  digitalWrite(RELAY_PIN, on ? HIGH : LOW);
  relayOn = on;
  if (on) {
    relayStartTime = millis();
    doorOpenedSinceUnlock = false;
  }
  Serial.println(on ? "RELAY=ON" : "RELAY=OFF");
}

void handleCommand(const char *cmd) {
  if (strcmp(cmd, "OPEN") == 0) {
    setRelay(true);            // OPEN lặp lại -> gia hạn thời gian mở khóa
  } else if (strcmp(cmd, "CLOSED") == 0 || strcmp(cmd, "CLOSE") == 0) {
    if (relayOn) setRelay(false);  // Pi báo cửa đã đóng -> khóa lại
  } else if (strcmp(cmd, "STATUS") == 0) {
    sendSensorStatus();
    sendDoorStatus();
    Serial.println(relayOn ? "RELAY=ON" : "RELAY=OFF");
  }
}

// Đọc Serial KHÔNG chặn (readStringUntil có thể đứng 1 s, bỏ lỡ cạnh cửa)
void pollSerial() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (cmdLen > 0) {
        cmdBuf[cmdLen] = '\0';
        handleCommand(cmdBuf);
        cmdLen = 0;
      }
    } else if (cmdLen < sizeof(cmdBuf) - 1) {
      cmdBuf[cmdLen++] = toupper(c);
    } else {
      cmdLen = 0;              // rác / quá dài -> bỏ
    }
  }
}

void pollDoor() {
  bool raw = readDoorClosedRaw();
  if (raw != doorClosedRaw) {
    doorClosedRaw = raw;
    doorRawChangedAt = millis();
  }
  if (doorClosedRaw != doorClosedStable && millis() - doorRawChangedAt >= DOOR_DEBOUNCE_MS) {
    doorClosedStable = doorClosedRaw;
    sendDoorStatus();
    if (!doorClosedStable) {
      doorOpenedSinceUnlock = true;
    } else if (relayOn) {
      delay(20);
      setRelay(false);         // cửa đã đóng hẳn -> khóa lại
    }
  }
}

void pollRelayTimeout() {
  if (!relayOn) return;
  unsigned long onFor = millis() - relayStartTime;
  if (!doorOpenedSinceUnlock && onFor >= UNLOCK_TIMEOUT_MS) {
    setRelay(false);           // không ai mở cửa -> khóa lại, Pi sẽ kết thúc phiên
  } else if (onFor >= RELAY_MAX_ON_MS) {
    setRelay(false);           // bảo vệ solenoid khi bị bật quá lâu
  }
}

void pollSensors() {
  bool changed = false;
  for (int i = 0; i < SENSOR_COUNT; i++) {
    int s = digitalRead(SENSOR_PINS[i]);
    if (s != previousState[i]) {
      previousState[i] = s;
      changed = true;
    }
  }
  if (changed) sendSensorStatus();
}

void setup() {
  Serial.begin(115200);

  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, LOW);

  pinMode(DOOR1_PIN, INPUT_PULLUP);
  pinMode(DOOR2_PIN, INPUT_PULLUP);

  for (int i = 0; i < SENSOR_COUNT; i++) {
    pinMode(SENSOR_PINS[i], INPUT_PULLUP);
    previousState[i] = digitalRead(SENSOR_PINS[i]);
  }

  doorClosedRaw = doorClosedStable = readDoorClosedRaw();

  sendSensorStatus();
  sendDoorStatus();
  Serial.println("RELAY=OFF");
}

void loop() {
  pollSerial();
  pollDoor();
  pollRelayTimeout();
  pollSensors();
  delay(10);
}
