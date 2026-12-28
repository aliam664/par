/*
 * barrier-arduino.ino — رابط سریال کامپیوتر ↔ مرکز کنترل راهبند BETTA B101F
 * ---------------------------------------------------------------------------
 * این فریمور روی آردوینو Uno/Nano اجرا می‌شود و «پروتکل خطی» نرم‌افزار
 * (barrier.py) را صحبت می‌کند:
 *
 *   PC → "OPEN 700"   → رلهٔ OPEN به مدت ms روشن، پاسخ "OK"
 *   PC → "CLOSE 700"  → رلهٔ CLOSE به مدت ms روشن، پاسخ "OK"
 *   PC → "STOP 700"   → رلهٔ STOP به مدت ms روشن (کنتاکت NC باز = توقف)، پاسخ "OK"
 *   PC → "STEP 700"   → فقط در STEP_MODE: رلهٔ پله‌ای (D12) به مدت ms روشن، پاسخ "OK"
 *                       (هر پالس = یک مرحلهٔ باز←توقف←بسته؛ تعداد پالس را نرم‌افزار می‌شمارد)
 *   PC → "TESTLOW 3000"  → فقط در STEP_MODE: پایهٔ 12 دقیقاً ms میلی‌ثانیه LOW (۰ ولت)، بعد رها — برای تشخیص نوع رله
 *   PC → "TESTHIGH 3000" → فقط در STEP_MODE: پایهٔ 12 دقیقاً ms میلی‌ثانیه HIGH (۵ ولت)، بعد رها
 *   PC → "TESTOFF"       → فقط در STEP_MODE: فوراً پایهٔ 12 را رها کن (INPUT) و همهٔ پالس‌ها را قطع کن
 *   PC → "STATE"      → پاسخ "STATE <green> <red>"   (از ورودی‌های فلاشر)
 *   PC → "PING"       → پاسخ "PONG"
 *   PC → "INFO"       → پاسخ "INFO FW=<نسخه> STEP_MODE=<0/1> TEST=<0/1>" (برای برنامهٔ تشخیص)
 *   پاسخ "BUSY" یعنی پالس/تست قبلی هنوز در جریان است؛ کامپیوتر باید چند لحظه صبر و دوباره تلاش کند.
 *
 * سیم‌کشی (همهٔ خروجی‌ها کنتاکت خشک‌اند؛ به ترمینال‌های برد هیچ ولتاژی ندهید):
 *   رلهٔ OPEN : COM ← GND برد بین ← NO
 *   رلهٔ CLOSE: COM ← GND برد بین ← NO
 *   رلهٔ STOP : COM ← GND برد بین ← NC   (در حالت عادی جامپر STOP–GND را وصل نگه می‌دارد؛
 *                                           با فرمان STOP، کنتاکت باز شده و بوم می‌ایستد)
 *
 * ── حالت پله‌ای (STEP_MODE=true) — بردهای تک‌شستی با یک کنتاکت START ──────────────
 * بعضی بردهای راهبند فقط یک ورودی شستی دارند: هر اتصال لحظه‌ای به آن، یک مرحله
 * جلو می‌رود (باز ← توقف ← بسته ← توقف …). در این حالت فقط یک رله لازم است:
 *   رلهٔ STEP : IN ← پایهٔ 12 آردوینو (D12)   |   برگشت سیگنال ← پایهٔ 13 (D13)
 *               GND تغذیهٔ ماژول ← پایهٔ GND آردوینو | VCC ماژول ← 5V
 *               COM ← ترمینال START برد      |   NO  ← ترمینال COM برد
 * (نام ترمینال‌های برد را از دفترچهٔ همان برد بگیرید؛ روی بعضی بردها START/COM است.)
 *
 * «وصل‌شدن ۱۲ و ۱۳» در کد: پایهٔ 13 در setup خروجی LOW می‌شود (سرِ برگشت ورودی رله).
 * هنگام فرمان STEP، پایهٔ 12 برای مدت پالس به LOW می‌رود؛ یعنی از طریق ورودی ماژول رله،
 * D12 به D13 وصل شده است — دقیقاً مثل جامپر دستی قبلی، ولی نرم‌افزاری و زمان‌دار.
 * تست خودکار هر دو حالت (LOW سپس HIGH): چون معلوم نیست ماژول اکتیو‌لو است یا اکتیو‌-های،
 * فریمور در هر فرمان STEP اول پایهٔ 12 را LOW و بعد با فاصله HIGH می‌کند؛ دقیقاً یکی از
 * آن دو رله را می‌زند و دیگری رله را خاموش نگه می‌دارد، پس در هر کلیک فقط یک پالس واقعی
 * به راهبند می‌رسد. (برای تست دستی هم لازم نیست سیم IN را به GND/5V بزنی.)
 * نرم‌افزار در حالت step فرمان "STEP <ms>" می‌فرستد و تعداد پالس لازم (۱ یا ۲) را
 * خودش حساب می‌کند؛ برای سازگاری، OPEN/CLOSE/STOP/LINK هم در این حالت همان کار را می‌کنند.
 * ⚠️ سیم GND تغذیهٔ ماژول رله روی پایهٔ GND آردوینو بماند (نه D13) تا جریان بوبین رله
 *    از پایهٔ 13 رد نشود. جامپر دستی بین D12 و D13 را هم بردارید.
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

// حالت پله‌ای (تک‌شستی): برای بردهایی که فقط یک کنتاکت START دارند و هر پالس یک
// مرحله (باز ← توقف ← بسته) جلو می‌رود. true کنید و رله را روی PIN_STEP ببندید.
const bool    STEP_MODE = true;   // در این بسته از اول روشن است — فقط Upload کنید
const uint8_t PIN_STEP  = 12;  // سیگنال IN ماژول رلهٔ پله‌ای؛ هنگام پالس به PIN_STEP_RETURN وصل می‌شود
const uint8_t PIN_STEP_RETURN = 13;  // سرِ دوم اتصال: در setup خروجی LOW (برگشت ورودی رله)

// ماژول‌های رلهٔ رایج «اکتیو-لو» هستند: LOW = رله روشن. اگر ماژول شما اکتیو-های است،
// این را false کنید (سیم‌کشی و منطق نرم‌افزار عوض نمی‌شود).
const bool RELAY_ACTIVE_LOW = true;

const char* const FW_VERSION = "2.3.0";   // نسخهٔ فریمور — برنامهٔ کامپیوتر با فرمان INFO می‌خواندش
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
Pulse stepPulse = {PIN_STEP, false, 0};   // در حالت STEP_MODE همهٔ فرمان‌ها این رله را پالس می‌دهند

void relayWrite(uint8_t pin, bool on) {
  digitalWrite(pin, (on == RELAY_ACTIVE_LOW) ? LOW : HIGH);
}

void startPulse(Pulse &p, unsigned long ms) {
  relayWrite(p.pin, true);
  p.active = true;
  p.until = millis() + ms;
}

// ── فرمان‌های تشخیص دستی (برای فایل diagnose-relay.py) ──────────────────────────
// پایهٔ 12 را برای مدت مشخص فقط LOW یا فقط HIGH نگه می‌دارد تا معلوم شود ماژول با
// کدام روشن می‌شود (کاربر چراغ/صدای رله را می‌بیند/می‌شنود). بعد از پالس: رها (INPUT).
uint8_t testStage = 0;                 // 0 بیکار، 1 در حال پالس تست
unsigned long testUntil = 0;
uint8_t autoStage = 0;                 // وضعیت توالی خودکار (این‌جا تعریف شده تا تست و خودکار همدیگر را ببینند)

void releaseStepPin() { pinMode(PIN_STEP, INPUT); }   // آزاد: بایاس خود ماژول رله را خاموش نگه می‌دارد

bool startTestPulse(uint8_t level, unsigned long ms) {
  if (testStage != 0 || autoStage != 0) return false;   // تست/توالی قبلی تمام نشده؛ رد می‌شود (پاسخ BUSY)
  pinMode(PIN_STEP, OUTPUT);
  digitalWrite(PIN_STEP, level);       // LOW = مثل IN به GND/13 ، HIGH = مثل IN به 5V
  testStage = 1;
  testUntil = millis() + ms;
  return true;
}

void updateTestPulse() {
  if (testStage != 0 && (long)(millis() - testUntil) >= 0) {
    releaseStepPin();
    testStage = 0;
  }
}

// ── تست خودکار دو حالت برای رلهٔ پله‌ای (بدون نیاز به تست دستی سیم) ──────────────
// SL1: LOW (اکتیو‌لو) → رها (INPUT) → SL2: HIGH (اکتیو‌-های) → رها. فقط یکی تق می‌زند.
unsigned long autoUntil = 0;           // autoStage بالا تعریف شده؛ 0 بیکار، 1 پالس LOW، 2 فاصله، 3 پالس HIGH
unsigned long autoPulseMs = DEFAULT_PULSE_MS;

bool startAutoPulse(unsigned long ms) {
  if (autoStage != 0 || testStage != 0) return false;   // توالی/تست قبلی تمام نشده؛ پالس تکراری نگیر (پاسخ BUSY)
  autoPulseMs = ms;
  pinMode(PIN_STEP, OUTPUT);
  digitalWrite(PIN_STEP, LOW);         // تلاش اول: مثل وصل‌کردن IN به GND/D13 (اکتیو‌لو)
  autoStage = 1;
  autoUntil = millis() + autoPulseMs;
  return true;
}

void updateAutoPulse() {
  if (autoStage == 0) return;
  unsigned long now = millis();
  if ((long)(now - autoUntil) < 0) return;
  if (autoStage == 1) {
    pinMode(PIN_STEP, INPUT);          // رها: بایاس خود ماژول رله را خاموش نگه می‌دارد
    autoStage = 2;
    autoUntil = now + 300;
  } else if (autoStage == 2) {
    pinMode(PIN_STEP, OUTPUT);
    digitalWrite(PIN_STEP, HIGH);      // تلاش دوم: مثل وصل‌کردن IN به 5V (اکتیو‌-های)
    autoStage = 3;
    autoUntil = now + autoPulseMs;
  } else {
    pinMode(PIN_STEP, INPUT);          // پایان: آزاد و بدون فرمان
    autoStage = 0;
  }
}

void updateOne(Pulse &p) {
  if (p.active && (long)(millis() - p.until) >= 0) {
    relayWrite(p.pin, false);
    p.active = false;
  }
}

void updatePulses() {
  for (Pulse &p : pulses) updateOne(p);
  if (STEP_MODE) {
    updateOne(stepPulse);
    updateAutoPulse();
    updateTestPulse();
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
  } else if (cmd == "INFO") {
    // اطلاعات فریمور برای برنامهٔ تشخیص: نسخه + روشن/خاموش بودن STEP_MODE و پشتیبانی تست
    Serial.print("INFO FW=");
    Serial.print(FW_VERSION);
    Serial.print(" STEP_MODE=");
    Serial.print(STEP_MODE ? 1 : 0);
    Serial.print(" TEST=");
    Serial.print(STEP_MODE ? 1 : 0);
    Serial.println();
  } else if (STEP_MODE && (cmd == "STEP" || cmd == "OPEN" || cmd == "CLOSE" || cmd == "STOP" || cmd == "LINK")) {
    // همین‌جا «وصل‌شدن ۱۲ به ۱۳» اتفاق می‌افتد: D12 پالس می‌خورد و چون D13 ثابت LOW است،
    // ورودی رله بین D12 و D13 وصل می‌شود. تست خودکار هر دو حالت (LOW سپس HIGH) یعنی
    // با هر نوع ماژول رله‌ای خودکار کار می‌کند، بدون تست دستی سیم و بدون تنظیم اکتیو.
    Serial.println(startAutoPulse(parseMs(arg)) ? "OK" : "BUSY");   // BUSY = توالی قبلی تمام نشده
  } else if (STEP_MODE && cmd == "TESTLOW") {
    // تشخیص نوع رله: ۱۲ فقط LOW (مثل وصل‌کردن دستی IN به GND/13) به مدت arg میلی‌ثانیه
    Serial.println(startTestPulse(LOW, parseMs(arg)) ? "OK" : "BUSY");
  } else if (STEP_MODE && cmd == "TESTHIGH") {
    // تشخیص نوع رله: ۱۲ فقط HIGH (مثل وصل‌کردن دستی IN به 5V) به مدت arg میلی‌ثانیه
    Serial.println(startTestPulse(HIGH, parseMs(arg)) ? "OK" : "BUSY");
  } else if (STEP_MODE && cmd == "TESTOFF") {
    autoStage = 0;      // هر توالی در حال اجرا را قطع و پایه را آزاد کن
    testStage = 0;
    releaseStepPin();
    Serial.println("OK");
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
  if (STEP_MODE) {
    pinMode(PIN_STEP_RETURN, OUTPUT);
    digitalWrite(PIN_STEP_RETURN, LOW);   // پایهٔ 13 = سرِ برگشت؛ وصل‌شدن 12 به 13 از همین‌جا آماده است
    pinMode(PIN_STEP, INPUT);   // آزاد: بایاس خود ماژول رله را خاموش نگه می‌دارد (هر دو نوع ماژول)
  }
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
