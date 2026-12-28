/*
 * barrier-simple.ino — ساده‌ترین کنترل راهبند تک‌شستی (پله‌ای) با یک شستی
 * ---------------------------------------------------------------------------
 * هر بار که شستی فشرده شود، رله فقط ۷۰۰ میلی‌ثانیه وصل می‌شود؛ یعنی راهبند
 * دقیقاً یک مرحله جلو می‌رود: باز ← توقف ← بسته ← توقف …
 * نگه‌داشتن شستی پالس را تکرار نمی‌کند (هر فشار = فقط یک پالس).
 *
 * سیم‌کشی:
 *   شستی      : بین پایهٔ D13 و GND آردوینو
 *   ماژول رله : IN ← D12 | GND ← GND | VCC ← 5V
 *   کنتاکت رله: COM ← ترمینال START برد راهبند | NO ← ترمینال COM برد
 *               (نام دقیق ترمینال‌ها را از دفترچهٔ همان برد بگیرید)
 *
 * ⚠️ به ترمینال‌های برد راهبند ولتاژ ندهید؛ رله فقط موازی شستی خود برد بسته می‌شود.
 *    سیم‌کشی را با برق قطع‌شده انجام دهید.
 *
 * نکتهٔ D13: روی بعضی بردها D13 یک LED داخلی دارد که با INPUT_PULLUP کمی روشن
 * دیده می‌شود؛ طبیعی است و روی کار شستی اثری ندارد.
 */

const uint8_t PIN_RELAY  = 12;   // خروجی به IN ماژول رله
const uint8_t PIN_BUTTON = 13;   // ورودی شستی (بین D13 و GND)

// ماژول‌های رلهٔ رایج اکتیو‌لو هستند (LOW = روشن). اگر رلهٔ شما برعکس کار کرد،
// این را false کنید.
const bool RELAY_ACTIVE_LOW = true;

const unsigned long PULSE_MS = 700;   // مدت هر پالس؛ اگر برد فرمان را نگرفت 1000 کنید

void relayWrite(bool on) {
  digitalWrite(PIN_RELAY, (on == RELAY_ACTIVE_LOW) ? LOW : HIGH);
}

void setup() {
  pinMode(PIN_BUTTON, INPUT_PULLUP);  // شستی: در حالت عادی HIGH، هنگام فشار LOW
  pinMode(PIN_RELAY, OUTPUT);
  relayWrite(false);                  // رله خاموش = راهبند بدون فرمان
}

void loop() {
  static bool wasPressed = false;
  bool pressed = (digitalRead(PIN_BUTTON) == LOW);

  if (pressed && !wasPressed) {       // فقط لبهٔ شروع فشار (نه نگه‌داشتن شستی)
    relayWrite(true);
    delay(PULSE_MS);                  // یک پالس تمیز به راهبند
    relayWrite(false);
    delay(50);                        // حذف لرزش کنتاکت شستی
  }

  wasPressed = pressed;
}
