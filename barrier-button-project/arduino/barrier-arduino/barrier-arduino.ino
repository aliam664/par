/*
 * barrier-arduino.ino — رابط سریال کامپیوتر ↔ مرکز کنترل راهبند (نسخهٔ ۲، دوکاناله)
 * ===========================================================================
 * این فریمور روی یک آردوینو Uno/Nano اجرا می‌شود و «پروتکل خطی» نرم‌افزار
 * (barrier.py) را صحبت می‌کند. از نسخهٔ ۲ به بعد دو حالت را با هم پشتیبانی می‌کند:
 *
 *   ۱) دو راهبند روی یک آردوینو  (STEP_MODE = true)  ← حالت پیش‌فرض
 *      کانال A → رلهٔ روی D12 (مثلاً بوم ورودی)
 *      کانال B → رلهٔ روی D13 (از فریمور ۲٫۱٫۰؛ در ۲٫۰٫۰ روی D11 بود)
 *      هر کانال ماشین‌حالت پالس مستقل خودش را دارد؛ BUSY یکی، دیگری را قفل نمی‌کند.
 *
 *   ۲) یک راهبند روی هر آردوینو  (STEP_MODE = true، فقط از کانال A استفاده می‌شود)
 *      همان سیم‌کشی قبلی: رله روی D12. نرم‌افزار در این حالت فرمان بدون پیشوند
 *      می‌فرستد (OPEN/STEP/STATE) و همین فریمور آن را به کانال A می‌دهد؛ یعنی
 *      دو آردوینو جدا (COM5 و COM6) هم بدون هیچ تغییری کار می‌کنند.
 *
 *   ۳) بردهای سه‌رله‌ای قدیمی (STEP_MODE = false) — تک‌کاناله: OPEN/CLOSE/STOP روی
 *      D2/D3/D4. در این حالت کانال B وجود ندارد و فرمان B: با ERR پاسخ می‌گیرد.
 *      (نیازی به این حالت ندارید؟ دست نزنید؛ پیش‌فرض همان حالت پله‌ای است.)
 *
 * ---------------------------------------------------------------------------
 * پروتکل (ASCII، پایان خط \n، سرعت 115200)
 *   PC → PING                    → PONG
 *   PC → INFO                    → INFO FW=2.1.0 CH=2 STEP_MODE=1 TEST=1
 *   PC → A:STEP 700              → A:OK      (پالس کانال A؛ BUSY اگر توالی قبلی تمام نشده)
 *   PC → B:OPEN 700              → B:OK      (در حالت پله‌ای OPEN/CLOSE/STOP/STEP/LINK همه یک پالس‌اند)
 *   PC → A:STATE                 → A:STATE <green> <red>
 *   PC → A:TESTLOW 3000          → A:OK      (فقط LOW نگه‌داشتن، برای تشخیص نوع رله)
 *   PC → A:TESTHIGH 3000         → A:OK      (فقط HIGH؛ یکی از این دو رله را می‌زند)
 *   PC → A:TESTOFF               → A:OK      (لغو پالس/تست همان کانال)
 *   فرمان بدون پیشوند (OPEN، STEP، STATE، …) = کانال A با پاسخ بدون پیشوند
 *   (سازگاری کامل با نرم‌افزار نسخه‌های قبلی و با نصب دو آردوینوی جدا)
 *
 * ---------------------------------------------------------------------------
 * چرا هر پالس دو مرحله دارد؟ (تست خودکار نوع رله)
 *   ماژول‌های رله یا «اکتیو-لو» هستند (IN=LOW روشن) یا «اکتیو-های» (IN=HIGH روشن).
 *   فریمور در هر پالس اول پایه را LOW و بعد از ۳۰۰ms برای همان مدت HIGH می‌کند؛
 *   دقیقاً یکی از آن دو رله را می‌زند و دیگری خاموش می‌ماند. پس سیم‌کشی/تنظیم
 *   اضافه لازم نیست. بین دو مرحله پایه «رها» (INPUT) می‌شود تا ماژول خاموش بماند.
 *   ⚠️ به همین دلیل هر پالس به‌طور کامل ۲×Pulse + ۳۰۰ms طول می‌کشد و نرم‌افزار
 *      این زمان را در فاصلهٔ دو پالس حساب می‌کند.
 *
 * ---------------------------------------------------------------------------
 * سیم‌کشی دو راهبند روی یک آردوینو (خلاصه؛ کامل در «راهنمای-اتصال-راهبند.md»)
 *   ماژول رلهٔ ۱ (کانال A): VCC→5V ، GND→GND ، IN→D12
 *   ماژول رلهٔ ۲ (کانال B): VCC→5V ، GND→GND ، IN→D13
 *   کنتاکت رلهٔ ۱: COM → GND برد بوم ورودی   |  NO → PUSH برد بوم ورودی
 *   کنتاکت رلهٔ ۲: COM → GND برد بوم خروجی  |  NO → PUSH برد بوم خروجی
 *   (NC هیچ‌جا وصل نمی‌شود؛ NC در حالت عادی بسته است و بوم فکر می‌کند دکمه فشرده است.)
 *   بازخورد فلاشر (اختیاری): سبز/قرمز بوم ورودی → D5/D6 ، بوم خروجی → D7/D8
 *   از طریق ماژول اپتوکوپلر ورودی ۲۲۰ ولت — هرگز مستقیم!
 *
 *   ⚠️ بین GND آردوینو و GND برد راهبند هیچ اتصالی ندهید: رله کنتاکت خشک است و
 *      ایزوله بودنش عمدی است. به ترمینال‌های برد (PUSH/OPEN/GND) ولتاژ ندهید.
 *   ⚠️ GND تغذیهٔ ماژول‌های رله روی پایهٔ GND آردوینو بماند (نه روی پایهٔ سیگنال).
 *      ⚠️⚠️ از فریمور ۲٫۱٫۰ کانال B روی D13 است: هیچ جامپر/اتصالی بین D12 و D13
 *      نگذارید (با اتصال آن‌ها، فرمان هر دو کانال یکی می‌شود). LED روی برد با پالس
 *      کانال B چشمک می‌زند — طبیعی است.
 *
 * رفتار ایمن در روشن‌شدن: همهٔ پایه‌ها در همان ابتدای setup به «رها/خاموش» می‌روند،
 * یعنی اگر آردوینو ری‌ست شود یا USB قطع شود هیچ بومی فرمان نمی‌گیرد و کلید/ریموت
 * دستی هر بوم مثل قبل کار می‌کند.
 *
 * سرعت سریال: 115200 (در تنظیمات سامانه هم همین را بگذارید).
 */

// ── پیکربندی ────────────────────────────────────────────────────────────────
const char* const FW_VERSION = "2.1.0";
const unsigned long BAUD = 115200;
const unsigned long DEFAULT_PULSE_MS = 700;
const unsigned long MAX_PULSE_MS = 5000;

// حالت پله‌ای (تک‌شستی): بردهایی که یک کنتاکت START/PUSH دارند و هر پالس یک مرحله
// (باز ← توقف ← بسته) جلو می‌رود. برای دو راهبند روی یک آردوینو همین را روشن بگذارید.
const bool STEP_MODE = true;

// ماژول‌های رلهٔ رایج «اکتیو-لو» هستند؛ در حالت پله‌ای فریمور خودش هر دو نوع را
// امتحان می‌کند، پس این مقدار فقط در حالت سه‌رله‌ای (STEP_MODE=false) استفاده می‌شود.
const bool RELAY_ACTIVE_LOW = true;

// حالت سه‌رله‌ای قدیمی (STEP_MODE=false)
const uint8_t PIN_OPEN  = 2;
const uint8_t PIN_CLOSE = 3;
const uint8_t PIN_STOP  = 4;

// رلهٔ پله‌ای هر کانال
const uint8_t PIN_STEP_A = 12;   // کانال A (بوم ورودی)
const uint8_t PIN_STEP_B = 13;   // کانال B (بوم خروجی) — فقط STEP_MODE (از فریمور ۲٫۱٫۰ روی D13)
const uint8_t PIN_STEP_RETURN = 11;  // آزاد شد: سرِ برگشت قدیمی D13 حالا خودِ کانال B است؛ این پایه بیکار و LOW می‌ماند

// ورودی‌های بازخورد فلاشر (LOW یعنی کنتاکت بسته = چراغ روشن)
const uint8_t PIN_GREEN_A = 5;
const uint8_t PIN_RED_A   = 6;
const uint8_t PIN_GREEN_B = 7;
const uint8_t PIN_RED_B   = 8;

// ── ماشین حالت هر کانال ─────────────────────────────────────────────────────
struct StepChan {
  uint8_t pin;              // پایهٔ IN ماژول رله
  uint8_t greenPin;
  uint8_t redPin;
  uint8_t autoStage;        // 0 بیکار، 1 پالس LOW، 2 فاصله، 3 پالس HIGH
  unsigned long autoUntil;
  unsigned long pulseMs;
  uint8_t testStage;        // 0 بیکار، 1 پالس تست
  unsigned long testUntil;
  uint8_t testLevel;
};

StepChan chanA = {PIN_STEP_A, PIN_GREEN_A, PIN_RED_A, 0, 0, DEFAULT_PULSE_MS, 0, 0, LOW};
StepChan chanB = {PIN_STEP_B, PIN_GREEN_B, PIN_RED_B, 0, 0, DEFAULT_PULSE_MS, 0, 0, LOW};

// ── حالت سه‌رله‌ای (فقط STEP_MODE=false) ─────────────────────────────────────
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

void updateOne(Pulse &p) {
  if (p.active && (long)(millis() - p.until) >= 0) {
    relayWrite(p.pin, false);
    p.active = false;
  }
}

// ── پالس کانال (حالت پله‌ای) ────────────────────────────────────────────────
void releaseStep(StepChan &c) { pinMode(c.pin, INPUT); }   // رها: هر دو نوع ماژول خاموش می‌مانند

bool startAuto(StepChan &c, unsigned long ms) {
  if (c.autoStage != 0 || c.testStage != 0) return false;    // توالی قبلی تمام نشده → BUSY
  c.pulseMs = ms;
  pinMode(c.pin, OUTPUT);
  digitalWrite(c.pin, LOW);                                  // مرحلهٔ ۱: مثل IN به GND (اکتیو-لو)
  c.autoStage = 1;
  c.autoUntil = millis() + c.pulseMs;
  return true;
}

void updateAuto(StepChan &c) {
  if (c.autoStage == 0) return;
  unsigned long now = millis();
  if ((long)(now - c.autoUntil) < 0) return;
  if (c.autoStage == 1) {
    releaseStep(c);
    c.autoStage = 2;
    c.autoUntil = now + 300;                                 // فاصلهٔ کوتاه بین دو تلاش
  } else if (c.autoStage == 2) {
    pinMode(c.pin, OUTPUT);
    digitalWrite(c.pin, HIGH);                               // مرحلهٔ ۲: مثل IN به 5V (اکتیو-های)
    c.autoStage = 3;
    c.autoUntil = now + c.pulseMs;
  } else {
    releaseStep(c);                                          // پایان: رها و بدون فرمان
    c.autoStage = 0;
  }
}

bool startTestPulse(StepChan &c, uint8_t level, unsigned long ms) {
  if (c.autoStage != 0 || c.testStage != 0) return false;
  pinMode(c.pin, OUTPUT);
  digitalWrite(c.pin, level);
  c.testLevel = level;
  c.testStage = 1;
  c.testUntil = millis() + ms;
  return true;
}

void updateTestPulse(StepChan &c) {
  if (c.testStage != 0 && (long)(millis() - c.testUntil) >= 0) {
    releaseStep(c);
    c.testStage = 0;
  }
}

void cancelChannel(StepChan &c) {
  c.autoStage = 0;
  c.testStage = 0;
  releaseStep(c);
}

// ── کمکی‌ها ─────────────────────────────────────────────────────────────────
unsigned long parseMs(const String &arg) {
  if (arg.length() == 0) return DEFAULT_PULSE_MS;
  long v = arg.toInt();
  if (v < 50) return DEFAULT_PULSE_MS;
  if (v > (long)MAX_PULSE_MS) return MAX_PULSE_MS;
  return (unsigned long)v;
}

StepChan &chanFor(uint8_t idx) { return (idx == 1) ? chanB : chanA; }

uint8_t greenPinFor(uint8_t idx) { return (STEP_MODE && idx == 1) ? PIN_GREEN_B : PIN_GREEN_A; }
uint8_t redPinFor(uint8_t idx)   { return (STEP_MODE && idx == 1) ? PIN_RED_B   : PIN_RED_A; }

uint8_t channelCount() { return STEP_MODE ? 2 : 1; }

void reply(const String &prefix, const String &text) {
  Serial.print(prefix);
  Serial.println(text);
}

void printState(const String &prefix, uint8_t idx) {
  int green = (digitalRead(greenPinFor(idx)) == LOW) ? 1 : 0;
  int red   = (digitalRead(redPinFor(idx)) == LOW) ? 1 : 0;
  Serial.print(prefix);
  Serial.print("STATE ");
  Serial.print(green);
  Serial.print(" ");
  Serial.println(red);
}

void printInfo() {
  // برنامهٔ کامپیوتر از همین خط می‌فهمد فریمور دوکاناله است یا نه (CH=2)
  Serial.print("INFO FW=");
  Serial.print(FW_VERSION);
  Serial.print(" CH=");
  Serial.print(channelCount());
  Serial.print(" STEP_MODE=");
  Serial.print(STEP_MODE ? 1 : 0);
  Serial.print(" TEST=");
  Serial.print(STEP_MODE ? 1 : 0);
  Serial.print(" PULSE=");
  Serial.println(DEFAULT_PULSE_MS);
}

// ── پردازش دستور ────────────────────────────────────────────────────────────
void handleLine(String line) {
  line.trim();
  if (line.length() == 0) return;
  line.toUpperCase();

  // پیشوند کانال: «A:OPEN 700» یا «B:STATE» — بدون پیشوند یعنی کانال A
  String prefix = "";
  uint8_t idx = 0;
  if (line.length() >= 2 && line.charAt(1) == ':') {
    char head = line.charAt(0);
    if (head == 'A' || head == 'B') {
      idx = (head == 'B') ? 1 : 0;
      prefix = String(head) + ":";
      line = line.substring(2);
      line.trim();
      if (line.length() == 0) { reply(prefix, "ERR"); return; }
    }
  }

  int sp = line.indexOf(' ');
  String cmd = (sp < 0) ? line : line.substring(0, sp);
  String arg = (sp < 0) ? String("") : line.substring(sp + 1);

  if (cmd == "PING") { Serial.println("PONG"); return; }
  if (cmd == "INFO") { printInfo(); return; }

  // در حالت تک‌کاناله (سه‌رله‌ای) کانال B وجود ندارد
  if (idx == 1 && !STEP_MODE) { reply(prefix, "ERR"); return; }

  if (STEP_MODE) {
    StepChan &c = chanFor(idx);
    if (cmd == "STEP" || cmd == "OPEN" || cmd == "CLOSE" || cmd == "STOP" || cmd == "LINK") {
      reply(prefix, startAuto(c, parseMs(arg)) ? "OK" : "BUSY");
    } else if (cmd == "TESTLOW") {
      reply(prefix, startTestPulse(c, LOW, parseMs(arg)) ? "OK" : "BUSY");
    } else if (cmd == "TESTHIGH") {
      reply(prefix, startTestPulse(c, HIGH, parseMs(arg)) ? "OK" : "BUSY");
    } else if (cmd == "TESTOFF") {
      cancelChannel(c);
      reply(prefix, "OK");
    } else if (cmd == "STATE") {
      printState(prefix, idx);
    } else {
      reply(prefix, "ERR");
    }
    return;
  }

  // حالت سه‌رله‌ای قدیمی (تک‌کاناله)
  if (cmd == "OPEN") {
    startPulse(pulses[0], parseMs(arg));
    reply(prefix, "OK");
  } else if (cmd == "CLOSE") {
    startPulse(pulses[1], parseMs(arg));
    reply(prefix, "OK");
  } else if (cmd == "STOP") {
    startPulse(pulses[2], parseMs(arg));
    reply(prefix, "OK");
  } else if (cmd == "STATE") {
    printState(prefix, 0);
  } else if (cmd == "TESTOFF") {
    reply(prefix, "OK");
  } else {
    reply(prefix, "ERR");
  }
}

// ── setup / loop ────────────────────────────────────────────────────────────
void setup() {
  // اول پین‌ها را به حالت امن ببر (قبل از Serial)
  pinMode(PIN_OPEN, OUTPUT);
  pinMode(PIN_CLOSE, OUTPUT);
  pinMode(PIN_STOP, OUTPUT);
  relayWrite(PIN_OPEN, false);
  relayWrite(PIN_CLOSE, false);
  relayWrite(PIN_STOP, false);      // NC بسته = جامپر STOP–GND وصل (حرکت مجاز)

  pinMode(PIN_GREEN_A, INPUT_PULLUP);
  pinMode(PIN_RED_A, INPUT_PULLUP);

  if (STEP_MODE) {
    pinMode(PIN_STEP_RETURN, OUTPUT);
    digitalWrite(PIN_STEP_RETURN, LOW);   // پایهٔ آزاد (از ۲٫۱٫۰ دیگر «سرِ برگشت» نیست؛ کانال B روی D13 است)
    releaseStep(chanA);
    releaseStep(chanB);
    pinMode(PIN_GREEN_B, INPUT_PULLUP);
    pinMode(PIN_RED_B, INPUT_PULLUP);
  }

  Serial.begin(BAUD);
}

void loop() {
  if (STEP_MODE) {
    updateAuto(chanA);
    updateAuto(chanB);
    updateTestPulse(chanA);
    updateTestPulse(chanB);
  } else {
    for (Pulse &p : pulses) updateOne(p);
  }

  while (Serial.available() > 0) {
    String line = Serial.readStringUntil('\n');
    handleLine(line);
  }
}
