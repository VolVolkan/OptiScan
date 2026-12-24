/*
 * 2D AUTONOMOUS MICROSCOPE SCANNER - FIRMWARE
 * Includes Watchdog, E-STOP, Relative Zero, and Python handshake.
 */

#define EN_PIN    8
#define X_STEP    2
#define X_DIR     5
#define Y_STEP    3
#define Y_DIR     6
#define Z_STEP    4
#define Z_DIR     7

// GT2 kayış (2 mm hatve) + 20 diş kasnak = tur başına 40 mm
// NEMA17 = 200 tam adım/tur. DRV8825 jumper yok = tam adım (1/1)
// steps_per_mm = 200 * mikroadim / (20 * 2) = 5.0
// (3 jumper takılırsa 1/32 -> 160.0). Python bağlanınca CFG ile üzerine yazar.
float steps_per_mm = 5.0;
int speed_us = 1200;      
int settle_ms = 1000;     
float max_x = 400.0;
float max_y = 400.0;

long current_x_steps = 0;
long current_y_steps = 0;

int grid_rows = 0;
int grid_cols = 0;
int current_r = 0;
int current_c = 0;
float step_x_mm = 0.0;
float step_y_mm = 0.0;

bool is_scanning = false;
bool is_paused = false;
bool e_stop_active = false;
bool waiting_for_next = false;
bool is_moving = false;
bool stop_requested = false;

unsigned long last_ping = 0;
const unsigned long PING_TIMEOUT = 1800; 

bool motors_enabled = false;
unsigned long last_motion_ms = 0;
const unsigned long IDLE_RELEASE_MS = 1000; // hareketsiz kalınca motorları bırak
bool idle_release = true;                    // HOLD:1 ile kapatılır (motorlar hep kilitli kalır)
const bool X2_TERS = false;                  // ikinci X motoru (Z sürücüsü): false = X ile aynı yön (aynı yönde monte), true = ayna montaj
const long RAMP_STEPS = 0;                  // 0 = rampa kapalı (tam adımda rezonansa sokuyordu)
const unsigned int RAMP_START_US = 3000;     // kalkış yarım-periyodu (µs)

void setup() {
  Serial.begin(115200);
  Serial.setTimeout(10); 

  pinMode(EN_PIN, OUTPUT);
  digitalWrite(EN_PIN, HIGH); 

  pinMode(X_STEP, OUTPUT); pinMode(X_DIR, OUTPUT);
  pinMode(Y_STEP, OUTPUT); pinMode(Y_DIR, OUTPUT);
  pinMode(Z_STEP, OUTPUT); pinMode(Z_DIR, OUTPUT);

  last_ping = millis();
}

void loop() {
  checkSerial();
  checkWatchdog();
  checkIdleRelease();

  if (stop_requested) {
    stop_requested = false;
    eveDon();
  }

  if (is_scanning && !is_paused && !e_stop_active && !waiting_for_next && !is_moving) {
    moveToNextGridPoint();
  }
}

// ---------------------------------------------------------
// MOTOR ENABLE / IDLE (sessizlik)
// ---------------------------------------------------------
// DRV8825 bekleme anında tam akım verdiği için motorlar ötüyor.
// Tarama yokken ve hareket bitince IDLE_RELEASE_MS sonra sürücüler kapatılır.
// ENABLE pini sürücünün iç adım sayacını SIFIRLAMAZ; tekrar açıldığında motor
// aynı fazdan devam eder, yazılımdaki konum (current_x/y_steps) korunur.
void enableMotors() {
  if (!motors_enabled) {
    digitalWrite(EN_PIN, LOW);
    motors_enabled = true;
    delay(200); // rotor yeniden açılınca yerine oturup durulsun, sonra adım at
  }
  last_motion_ms = millis();
}

void disableMotors() {
  digitalWrite(EN_PIN, HIGH);
  motors_enabled = false;
}

void checkIdleRelease() {
  if (idle_release && motors_enabled && !is_scanning && !is_moving &&
      millis() - last_motion_ms > IDLE_RELEASE_MS) {
    disableMotors();
  }
}

// ---------------------------------------------------------
// HAREKET FONKSİYONLARI
// ---------------------------------------------------------
// Rampalı (ivmeli) adım gecikmesi: kalkış/duruşta yavaş, ortada speed_us.
// Tam adımda ivmesiz kalkış adım kaçırtır -> mesafe hatası ve gürültü.
unsigned int rampDelay(long i, long n) {
  long r = min(i, n - 1 - i);
  if (r >= RAMP_STEPS) return speed_us;
  unsigned int start_us = max((unsigned int)speed_us, (unsigned int)RAMP_START_US);
  return speed_us + (unsigned int)(((long)(start_us - speed_us) * (RAMP_STEPS - r)) / RAMP_STEPS);
}

// axis: 'X' (X + Z ikiz motor) veya 'Y'. Dönüş: true = tamamlandı.
bool stepAxis(char axis, long delta, bool abortOnStop) {
  if (delta == 0) return true;
  bool dir = (delta > 0);
  long n = labs(delta);
  if (axis == 'X') {
    digitalWrite(X_DIR, dir ? HIGH : LOW);
    digitalWrite(Z_DIR, (dir != X2_TERS) ? HIGH : LOW);
  } else {
    digitalWrite(Y_DIR, dir ? HIGH : LOW);
  }
  delayMicroseconds(5); // DRV8825 DIR setup süresi

  for (long i = 0; i < n; i++) {
    checkSerial();
    if (e_stop_active || (abortOnStop && stop_requested)) return false;

    unsigned int d = rampDelay(i, n);
    if (axis == 'X') {
      digitalWrite(X_STEP, HIGH); digitalWrite(Z_STEP, HIGH);
      delayMicroseconds(d);
      digitalWrite(X_STEP, LOW);  digitalWrite(Z_STEP, LOW);
      delayMicroseconds(d);
      current_x_steps += (dir ? 1 : -1);
    } else {
      digitalWrite(Y_STEP, HIGH); delayMicroseconds(d);
      digitalWrite(Y_STEP, LOW);  delayMicroseconds(d);
      current_y_steps += (dir ? 1 : -1);
    }
  }
  last_motion_ms = millis();
  return true;
}

long mmToSteps(float mm) {
  // (long) kesmesi yerine en yakına yuvarla
  return lround(mm * steps_per_mm);
}

void moveToSteps(long target_x, long target_y) {
  is_moving = true;
  enableMotors();
  if (stepAxis('X', target_x - current_x_steps, true)) {
    stepAxis('Y', target_y - current_y_steps, true);
  }
  last_motion_ms = millis();
  is_moving = false;
}

void moveToNextGridPoint() {
  if (current_r >= grid_rows) {
    is_scanning = false;
    eveDon();
    return;
  }
  int target_c = current_c;
  if (current_r % 2 != 0) target_c = (grid_cols - 1) - current_c;
  long target_x_steps = mmToSteps(target_c * step_x_mm);
  long target_y_steps = mmToSteps(current_r * step_y_mm);
  moveToSteps(target_x_steps, target_y_steps);

  if (e_stop_active || stop_requested) return;
  delay(settle_ms); 
  Serial.print("CAPTURE:"); Serial.print(current_r); Serial.print(","); Serial.println(target_c);
  waiting_for_next = true;
}

void eveDon() {
  if (current_x_steps != 0 || current_y_steps != 0) {
    is_moving = true;
    enableMotors();
    if (stepAxis('Y', -current_y_steps, false)) {
      stepAxis('X', -current_x_steps, false);
    }
    is_moving = false;
  }

  if (e_stop_active) {
    Serial.println("HOME_ABORTED");
  } else {
    disableMotors();
    Serial.println("HOME_DONE");
  }
}

// ---------------------------------------------------------
// GÜVENLİK VE HABERLEŞME
// ---------------------------------------------------------
void checkWatchdog() {
  if (e_stop_active) return; 
  if (is_scanning || current_x_steps != 0 || current_y_steps != 0) {
    if (millis() - last_ping > PING_TIMEOUT) {
      Serial.println("HATA: Watchdog Timeout! PC baglantisi koptu. Eve donuluyor...");
      is_scanning = false; is_paused = false; waiting_for_next = false; stop_requested = false;
      eveDon(); 
    }
  } else {
    last_ping = millis(); 
  }
}

void checkSerial() {
  while (Serial.available() > 0) {
    String cmd = Serial.readStringUntil('\n');
    cmd.trim();
    if (cmd.length() == 0) continue;

    if (cmd == "PING") last_ping = millis();
    else if (cmd == "ESTOP") {
      e_stop_active = true; is_scanning = false; is_paused = false; waiting_for_next = false; stop_requested = false;
      disableMotors();
      current_x_steps = 0; current_y_steps = 0; 
      Serial.println("HATA: ACIL STOP BUTTON PRESSED!");
    } 
    else if (cmd == "STOP") { 
      is_scanning = false; waiting_for_next = false; 
      if (is_moving) {
        stop_requested = true; 
      } else {
        eveDon(); 
      }
    } 
    else if (cmd == "PAUSE") is_paused = true;
    else if (cmd == "RESUME") is_paused = false;
    else if (cmd == "ZERO") {
      if (is_moving || is_scanning) return;
      // Motor kapalıyken elle itildiyse, açıldığı an rotor sürücünün hatırladığı
      // faza göre en yakın noktaya sıçrar (±2 tam adım). Önce motoru açıp bu
      // sıçramayı ŞİMDİ yaptırıyoruz, rotor oturunca sıfırı alıyoruz. Böylece
      // sonraki hiçbir harekette sıfır noktası kaymaz.
      e_stop_active = false;
      enableMotors();
      delay(150);
      current_x_steps = 0; current_y_steps = 0;
      last_motion_ms = millis();
      Serial.println("ZERO_SET");
    }
    else if (cmd.startsWith("HOLD:")) {
      idle_release = (cmd.substring(5).toInt() == 0);
      if (!idle_release) enableMotors();
      Serial.println(idle_release ? "HOLD_OFF" : "HOLD_ON");
    }
    
    else if (cmd.startsWith("JOG:")) {
      if (is_moving || is_scanning) return; 
      int c1 = cmd.indexOf(':'), c2 = cmd.indexOf(',');
      if (c1 > 0 && c2 > 0) {
        String axis = cmd.substring(c1 + 1, c2);
        float dist_mm = cmd.substring(c2 + 1).toFloat();
        long step_farki = mmToSteps(dist_mm);
        
        e_stop_active = false; stop_requested = false;
        if (axis == "X") moveToSteps(current_x_steps + step_farki, current_y_steps);
        if (axis == "Y") moveToSteps(current_x_steps, current_y_steps + step_farki);
        Serial.println("JOG_DONE");
      }
    }
    else if (cmd.startsWith("CFG:")) {
      if (is_moving) return;
      int first = cmd.indexOf(':'), c1 = cmd.indexOf(',', first), c2 = cmd.indexOf(',', c1 + 1), c3 = cmd.indexOf(',', c2 + 1), c4 = cmd.indexOf(',', c3 + 1);
      if (c1 > 0 && c2 > 0 && c3 > 0 && c4 > 0) {
        steps_per_mm = cmd.substring(first + 1, c1).toFloat(); speed_us = cmd.substring(c1 + 1, c2).toInt();
        settle_ms = cmd.substring(c2 + 1, c3).toInt(); max_x = cmd.substring(c3 + 1, c4).toFloat(); max_y = cmd.substring(c4 + 1).toFloat();
        if (steps_per_mm <= 0.0) steps_per_mm = 5.0;
        if (speed_us < 30) speed_us = 30;
        if (speed_us > 16000) speed_us = 16000; // delayMicroseconds() 16383 µs üstünde hatalı
        Serial.print("CFG_OK steps/mm="); Serial.println(steps_per_mm, 3);
      }
    } 
    else if (cmd == "NEXT") {
      if (is_scanning && waiting_for_next) {
        waiting_for_next = false; current_c++;
        if (current_c >= grid_cols) { current_c = 0; current_r++; }
      }
    }
    else {
      if (is_moving) return; 
      int c1 = cmd.indexOf(','), c2 = cmd.indexOf(',', c1 + 1), c3 = cmd.indexOf(',', c2 + 1);
      if (c1 > 0 && c2 > 0 && c3 > 0 && !cmd.startsWith("CFG:") && !cmd.startsWith("JOG:")) {
        float x_cm = cmd.substring(0, c1).toFloat(), y_cm = cmd.substring(c1 + 1, c2).toFloat();
        step_x_mm = cmd.substring(c2 + 1, c3).toFloat(), step_y_mm = cmd.substring(c3 + 1).toFloat();
        grid_cols = max(1, (int)ceil((x_cm * 10.0) / step_x_mm)); grid_rows = max(1, (int)ceil((y_cm * 10.0) / step_y_mm));
        current_r = 0; current_c = 0; is_scanning = true; is_paused = false; e_stop_active = false; waiting_for_next = false; stop_requested = false;
        enableMotors();
        Serial.print("GRID_INFO:"); Serial.print(grid_rows); Serial.print(","); Serial.println(grid_cols);
      }
    }
  }
}