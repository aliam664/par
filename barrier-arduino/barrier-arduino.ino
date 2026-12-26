/*
 * barrier-arduino.ino — رابط سریال کامپیوتر ↔ مرکز کنترل راهبند BETTA B101F
 * ---------------------------------------------------------------------------
 * این فریمور روی آردوینو Uno/Nano اجرا می‌شود و «پروتکل خطی» نرم‌افزار
 * (barrier.py) را صحبت می‌کند:
 *
 *   PC → "OPEN 700"   → رلهٔ OPEN به مدت ms روشن، پاسخ "OK"
 *   PC → "CLOSE 700"  → رلهٔ CLOSE به مدت ms روشن، پاسخ "OK"
 *   PC → "STOP 700"   → رلهٔ STOP به مدت ms روشن (کنتاکت NC باز = توقف)، پاسخ "OK"
 *   PC → "STATE"      → پاسخ "STATE <green> <red>"   (از ورودی‌های فلاشر)
 *   PC → "PING"       → پاسخ "PONG"
 *
 * سیم‌کشی (همهٔ خروجی‌ها کنتاکت خشک‌اند؛ به ترمینال‌های برد هیچ ولتاژی ندهید):
 *   رلهٔ OPEN : COM ← GND برد بین ← NO
 *   رلهٔ CLOSE: COM ← GND برد بین ← NO
 *   رلهٔ STOP : COM ← GND برد بین ← NC   (در حالت عادی جامپر STOP–GND را وصل نگه می‌دارد؛
 *                                           با فرمان STOP، کنتاکت باز شده و بوم می‌ایستد)
 *   ورودی GREEN (پین 5): خروجی ماژول ایزولهٔ خواندن کنتاکت فلاشر سبز برد
 *   ورودی RED   (پین 6): خروجی ماژول ایزولهٔ خواندن کنتاکت فلاشر قرمز برد
 *
 * ⚠️ کنتاکت‌های فلاشر برد (GREEN/COM/RED) به لامپ ۲۲۰ ولت وصل‌اند و روی آن‌ها
 *    ولتاژ برق شهر است. هرگز آن‌ها را مستقیم به آردوینو وصل نکنید؛ فقط از
 *    ماژول ورودی ایزولهٔ ۲۲۰ ولت (اپتوکوپلر AC) استفاده کنید که خروجی‌اش
 *    سطح منطقی ۵ ولت بدهد. راهنمای کامل: «راهنمای-اتصال-راهبند.md»
 *
 * رفتار ایمن در روشن‌شدن: پین‌ها در همان ابتدای setup به حالت امن می‌روند:
 *   OPEN/CLOSE خاموش، STOP خاموش (= کنتاکت NC بسته = جامپر وصل = حرکت مجاز).
 *   یعنی اگر آردوینو ریست شود یا USB قطع شود، راهبند مثل حالت دستی کار می‌کند
 *   و نرم‌افزار فقط فرمان خودکارش را از دست می‌دهد.
 *
 * سرعت سریال: 115200 (در تنظیمات سامانه هم همین را بگذارید).
 */

// ── پین‌ها (قابل تغییر) ────────────────────────────────────────────────────
const uint8_t PIN_OPEN  = 2;   // رلهٔ فرمان بازشو
const uint8_t PIN_CLOSE = 3;   // رلهٔ فرمان بسته‌شو
const uint8_t PIN_STOP  = 4;   // رلهٔ توقف (کنتاکت NC آن بین STOP و GND برد)
const uint8_t PIN_GREEN = 5;   // ورودی: فلاشر سبز = بوم کاملاً باز (LOW یعنی کنتاکت بسته)
const uint8_t PIN_RED   = 6;   // ورودی: فلاشر قرمز = بسته/در حرکت (LOW یعنی کنتاکت بسته)

// ماژول‌های رلهٔ رایج «اکتیو-لو» هستند: LOW = رله روشن. اگر ماژول شما اکتیو-های است،
// این را false کنید (سیم‌کشی و منطق نرم‌افزار عوض نمی‌شود).
const bool RELAY_ACTIVE_LOW = true;

const unsigned long BAUD = 115200;
const unsigned long DEFAULT_PULSE_MS = 700;
const unsigned long MAX_PULSE_MS = 5000;

// ── وضعیت پالس‌ها ──────────────────────────────────────────────────────────
struct Pulse {
  uint8_t pin;
  bool active;
  unsigned long until;
};
Pulse pulses[3] = {{PIN_OPEN, false, 0}, {PIN_CLOSE, false, 0}, {PIN_STOP, false, 0}};

void relayWrite(uint8_t pin, bool on) {
  digitalWrite(pin, (on == RELAY_ACTIVE_LOW) ? LOW : HIGH);
}

void startPulse(Pulse &p, unsigned long ms) {
  relayWrite(p.pin, true);
  p.active = true;
  p.until = millis() + ms;
}

void updatePulses() {
  unsigned long now = millis();
  for (Pulse &p : pulses) {
    if (p.active && (long)(now - p.until) >= 0) {
      relayWrite(p.pin, false);
      p.active = false;
    }
  }
}

unsigned long parseMs(const String &arg) {
  if (arg.length() == 0) return DEFAULT_PULSE_MS;
  long v = arg.toInt();
  if (v < 50) return DEFAULT_PULSE_MS;
  if (v > (long)MAX_PULSE_MS) return MAX_PULSE_MS;
  return (unsigned long)v;
}

void handleLine(String line) {
  line.trim();
  if (line.length() == 0) return;
  line.toUpperCase();
  int sp = line.indexOf(' ');
  String cmd = (sp < 0) ? line : line.substring(0, sp);
  String arg = (sp < 0) ? String("") : line.substring(sp + 1);

  if (cmd == "PING") {
    Serial.println("PONG");
  } else if (cmd == "OPEN") {
    startPulse(pulses[0], parseMs(arg));
    Serial.println("OK");
  } else if (cmd == "CLOSE") {
    startPulse(pulses[1], parseMs(arg));
    Serial.println("OK");
  } else if (cmd == "STOP") {
    startPulse(pulses[2], parseMs(arg));
    Serial.println("OK");
  } else if (cmd == "STATE") {
    int green = (digitalRead(PIN_GREEN) == LOW) ? 1 : 0;
    int red = (digitalRead(PIN_RED) == LOW) ? 1 : 0;
    Serial.print("STATE ");
    Serial.print(green);
    Serial.print(" ");
    Serial.println(red);
  } else {
    Serial.println("ERR");
  }
}

void setup() {
  // اول از همه پین‌ها را به حالت امن ببر (قبل از Serial که ممکن است طول بکشد)
  pinMode(PIN_OPEN, OUTPUT);
  pinMode(PIN_CLOSE, OUTPUT);
  pinMode(PIN_STOP, OUTPUT);
  relayWrite(PIN_OPEN, false);
  relayWrite(PIN_CLOSE, false);
  relayWrite(PIN_STOP, false);   // کنتاکت NC بسته = جامپر STOP–GND وصل (حرکت مجاز)
  pinMode(PIN_GREEN, INPUT_PULLUP);
  pinMode(PIN_RED, INPUT_PULLUP);
  Serial.begin(BAUD);
}

void loop() {
  updatePulses();
  while (Serial.available() > 0) {
    String line = Serial.readStringUntil('\n');
    handleLine(line);
  }
}
