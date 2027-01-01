/* ═══════════════════════════════════════════════════════════════════════════
   پارکینگ هوشمند — appearance.js (فقط حالت ساده /easy.html)
   تنظیمات ظاهری در یک فایل مستقل (localStorage: parking.easyAppearance):
     تم (روشن/تیره/خودکار)، رنگ اصلی، رنگ پس‌زمینه، زبان (فارسی/انگلیسی)،
     اندازهٔ فونت، انیمیشن‌ها، شفافیت پنل‌ها + ترجمهٔ متن‌های حالت ساده.
   هیچ چیزی در سرور، دیتابیس یا حالت پیشرفته تغییر نمی‌دهد.
   ═══════════════════════════════════════════════════════════════════════════ */
'use strict';

/* ───────────────────────────── ذخیره‌سازی ───────────────────────────── */
const EZ_AP_KEY = 'parking.easyAppearance';
const EZ_ACCENTS = {
  blue:   { fa: 'آبی', en: 'Blue', c: '#6c8cff', c2: '#3b5bdb' },
  green:  { fa: 'سبز', en: 'Green', c: '#22c55e', c2: '#15803d' },
  purple: { fa: 'بنفش', en: 'Purple', c: '#a78bfa', c2: '#7c3aed' },
  teal:   { fa: 'فیروزه‌ای', en: 'Teal', c: '#14b8a6', c2: '#0f766e' },
  red:    { fa: 'قرمز', en: 'Red', c: '#f43f5e', c2: '#be123c' },
  orange: { fa: 'نارنجی', en: 'Orange', c: '#fb923c', c2: '#ea580c' },
};
const EZ_BGS = {
  default: { fa: 'پیش‌فرض', en: 'Default' },
  navy:    { fa: 'سرمه‌ای', en: 'Navy' },
  slate:   { fa: 'خاکستری', en: 'Slate' },
  mint:    { fa: 'نعنایی', en: 'Mint' },
  warm:    { fa: 'گرم', en: 'Warm' },
  rose:    { fa: 'صورتی', en: 'Rose' },
};
/* v1.24.0 — تم‌های آمادهٔ کاملاً متفاوت + شخصی‌سازی گسترده + حالت نمایش دوم */
const EZ_SKINS = {
  classic: { fa: 'کلاسیک', en: 'Classic', dark: null, accent: '' },
  ocean:   { fa: 'اقیانوس', en: 'Ocean', dark: true, accent: 'teal' },
  sunset:  { fa: 'غروب', en: 'Sunset', dark: true, accent: 'orange' },
  emerald: { fa: 'زمرد', en: 'Emerald', dark: true, accent: 'green' },
  neon:    { fa: 'نئون', en: 'Neon', dark: true, accent: 'purple' },
  glass:   { fa: 'شیشه‌ای', en: 'Glass', dark: true, accent: 'blue' },
  paper:   { fa: 'کاغذی', en: 'Paper', dark: false, accent: 'orange' },
};
const EZ_RADII = { sharp: { fa: 'تیز', en: 'Sharp' }, soft: { fa: 'نرم', en: 'Soft' }, round: { fa: 'گرد', en: 'Round' } };
const EZ_PATTERNS = { none: { fa: 'ساده', en: 'Plain' }, grid: { fa: 'شبکه', en: 'Grid' }, dots: { fa: 'نقطه‌ای', en: 'Dots' }, glow: { fa: 'درخشش', en: 'Glow' } };
const EZ_HEX = /^#[0-9a-fA-F]{6}$/;
const EZ_AP_DEFAULTS = { theme: 'dark', accent: 'blue', bg: 'default', lang: 'fa',
                         font: 'md', anim: true, opacity: 100,
                         skin: 'classic', radius: 'soft', pattern: 'none',
                         layout: 'classic', customAccent: '' };

function ezApLoad() {
  const d = { ...EZ_AP_DEFAULTS };
  try {
    const raw = JSON.parse(localStorage.getItem(EZ_AP_KEY) || '{}') || {};
    for (const k of Object.keys(d)) {
      if (Object.prototype.hasOwnProperty.call(raw, k)) d[k] = raw[k];
    }
  } catch { /* مقادیر پیش‌فرض */ }
  if (!EZ_ACCENTS[d.accent] && d.accent !== 'custom') d.accent = 'blue';
  if (!EZ_BGS[d.bg]) d.bg = 'default';
  if (!EZ_SKINS[d.skin]) d.skin = 'classic';
  if (!EZ_RADII[d.radius]) d.radius = 'soft';
  if (!EZ_PATTERNS[d.pattern]) d.pattern = 'none';
  if (!['classic', 'modern', 'design3', 'design4'].includes(d.layout)) d.layout = 'classic';
  if (!EZ_HEX.test(d.customAccent || '')) d.customAccent = '';
  if (!['light', 'dark', 'auto'].includes(d.theme)) d.theme = 'dark';
  if (!['fa', 'en'].includes(d.lang)) d.lang = 'fa';
  if (!['sm', 'md', 'lg'].includes(d.font)) d.font = 'md';
  d.anim = d.anim !== false;
  d.opacity = Math.min(100, Math.max(60, Number(d.opacity) || 100));
  return d;
}
var ezApState = ezApLoad();

function ezApSave() {
  try { localStorage.setItem(EZ_AP_KEY, JSON.stringify(ezApState)); } catch { /* ignore */ }
}

/* ───────────────────────────── زبان و اعداد ───────────────────────────── */
function ezLang() { return ezApState.lang === 'en' ? 'en' : 'fa'; }

/* اعداد: فارسی در حالت فارسی، لاتین در حالت انگلیسی */
function ezNum(n) {
  return ezLang() === 'en' ? String(n ?? '') : fa(n);
}

/* ترجمهٔ متن‌های حالت ساده (کلید = متن فارسی) */
const AP_EN = {
  /* static html */
  'ایران LPR — حالت ساده': 'Iran LPR — Simple Mode',
  'پارکینگ هوشمند': 'Smart Parking',
  'حالت ساده': 'Simple Mode',
  'ساعت و تاریخ': 'Clock and date',
  'سامانه': 'System',
  'صداها': 'Sounds',
  'صدا: روشن': 'Sound: On',
  'صدا: بی‌صدا': 'Sound: Muted',
  'تمام‌صفحه': 'Fullscreen',
  'خروج از تمام‌صفحه': 'Exit fullscreen',
  'حالت کامل': 'Advanced Mode',
  'ظاهر': 'Appearance',
  'راهنما': 'Help',
  'بستن': 'Close',
  'درباره ما': 'About Us',
  'راه‌های ارتباطی:': 'Contact us:',
  'راه‌های ارتباطی': 'Contact channels',
  'با ما در ارتباط باشید': 'Get in touch with us',
  'برای هماهنگی، پرسش یا راهنمایی، از یکی از راه‌های ارتباطی زیر با ما در تماس باشید.':
    'For coordination, questions, or guidance, reach out through any of the contact channels below.',
  'شماره تماس': 'Phone number',
  'تلگرام': 'Telegram',
  'ایمیل': 'Email',
  'ارسال ایمیل': 'Send email',
  'تماس تلفنی': 'Call us',
  'باز کردن تلگرام': 'Open Telegram',
  'کپی': 'Copy',
  'کپی شد': 'Copied',
  'کپی نشد': 'Copy failed',
  'کپی نشد — دستی انتخاب کنید': 'Copy failed — select the value manually',
  'ارتباط با سامانه قطع شد — برنامه (پنجرهٔ run.bat) را بررسی کنید؛ تصویر ممکن است ثابت مانده باشد.':
    'Connection to the system lost — check the app window (run.bat); the image may be frozen.',
  'نتیجهٔ تشخیص': 'Recognition result',
  'در انتظار خودرو': 'Waiting for vehicle',
  'خودرو را مقابل دوربین نگه دارید': 'Keep the vehicle in front of the camera',
  'تصویر مالک خودرو': 'Owner photo',
  '＋ عکس': '＋ Photo',
  'دوربین خاموش است': 'Camera is off',
  'دوربین دوم خاموش است': 'Second camera is off',
  'خاموش': 'Off',
  'دوربین اول': 'Camera 1',
  'دوربین دوم': 'Camera 2',
  'انتخاب دوربین': 'Select camera',
  'انتخاب دوربین دوم': 'Select second camera',
  '▶ شروع دوربین': '▶ Start camera',
  '▶ شروع دوربین دوم': '▶ Start second camera',
  '■ توقف': '■ Stop',
  '＋ دوربین دوم': '＋ Second camera',
  'حذف دوربین دوم': 'Remove second camera',
  'تاریخچهٔ پلاک‌ها': 'Plate history',
  'تاریخچه پلاک‌ها': 'Plate history',
  'بایگانی ↧': 'Archive ↧',
  'ساخت فایل اکسل و پوشه‌های عکس': 'Create Excel file and photo folders',
  'فعلاً ترددی ثبت نشده است': 'No entries recorded yet',
  'انتخاب صدا برای هر وضعیت': 'Sound for each state',
  'بستن پنجرهٔ صدا': 'Close sound dialog',
  'وضعیت سامانه': 'System status',
  'دوربین‌ها': 'Cameras',
  'موتور پلاک‌خوانی': 'Engine',
  'پلاک‌های امروز': "Today's plates",
  'آخرین پلاک ثبت‌شده': 'Last recorded plate',
  'کپی پلاک': 'Copy plate',
  'مشاهده تصویر': 'View image',
  'پاک‌سازی نمایش': 'Clear display',
  'فعال': 'Active',
  'غیرفعال': 'Inactive',
  'آماده': 'Standby',
  'خطا': 'Error',
  'قطع': 'Offline',

  /* ترجمه‌های پویا */
  'وب‌کم': 'Webcam',
  'وب‌کم این دستگاه': 'This device webcam',
  '— دوربین دوم خاموش —': '— Second camera off —',
  'در حال اتصال…': 'Connecting…',
  'در حال باز کردن دوربین…': 'Opening camera…',
  'زنده': 'Live',
  'وصل نشد': 'Not connected',
  'دوربین وصل نشد': 'Camera not connected',
  'دوربین دوم وصل نشد': 'Second camera not connected',
  'وب‌کم روی این آدرس کار نمی‌کند': 'Webcam does not work on this address',
  'وب‌کم دوم روی این آدرس کار نمی‌کند': 'Second webcam does not work on this address',
  'برنامه را از http://localhost:8000 یا https باز کنید (نه از {host}). مرورگرها روی آدرس IP اجازهٔ دوربین نمی‌دهند.':
    'Open the app from http://localhost:8000 or https (not {host}). Browsers block camera access on a plain IP address.',
  'برنامه را از http://localhost:8000 یا https باز کنید (نه از {host}).':
    'Open the app from http://localhost:8000 or https (not {host}).',
  'مرورگر منتظر اجازهٔ دوربین است': 'Browser is waiting for camera permission',
  'بالای صفحه (نوار آدرس) روی آیکون دوربین یا 🔒 بزنید و «اجازه دادن» را انتخاب کنید. اگر پنجره‌ای باز نشد، یک بار F5 بزنید.':
    'Click the camera or lock icon in the address bar and choose "Allow". If no dialog opened, press F5 once.',
  'وب‌کم فعال شد': 'Webcam is on',
  'وب‌کم فعال شد — خودرو را مقابل آن نگه دارید': 'Webcam is on — hold the vehicle in front of it',
  'دوربین خاموش شد': 'Camera turned off',
  'دوربین دوم خاموش شد': 'Second camera turned off',
  'دوربین دوم فعال شد': 'Second camera is on',
  'دوربین دوم انتخاب نشده': 'Second camera not selected',
  'از منوی بالای کاشی دوم یک دوربین انتخاب کنید.': 'Choose a camera from the menu above the second tile.',
  'آدرس دوربین و شبکه را بررسی کنید (از «حالت کامل» ← بخش دوربین‌ها).':
    'Check the camera address and network (Advanced Mode → Cameras).',
  'دسترسی وب‌کم رد شد': 'Webcam permission denied',
  'در نوار آدرس مرورگر روی آیکون 🔒 / دوربین بزنید و «دوربین» را روی Allow (اجازه) بگذارید، بعد صفحه را رفرش کنید. اگر ویندوز اجازه را بسته، از Settings → Privacy & security → Camera هم روشنش کنید.':
    'Click the lock or camera icon in the address bar and set Camera to Allow, then refresh the page. If Windows blocks it, turn it on in Settings → Privacy & security → Camera.',
  'وب‌کمی پیدا نشد': 'No webcam found',
  'هیچ دوربینی به این دستگاه وصل نیست یا ویندوز آن را نمی‌بیند. یک وب‌کم USB وصل کنید، یا از «تصویر» / «فیلم کوتاه» / «تصویر نمونه» استفاده کنید (همه بدون دوربین کار می‌کنند).':
    'No camera is connected or Windows cannot see it. Connect a USB webcam, or use the image / short video / sample image options (all work without a camera).',
  'وب‌کم مشغول است': 'Webcam is busy',
  'یک برنامهٔ دیگر (Teams، Zoom، Camera، مرورگر دیگر) دارد از دوربین استفاده می‌کند. آن را ببندید و دوباره «شروع وب‌کم» را بزنید.':
    'Another app (Teams, Zoom, Camera, another browser) is using the camera. Close it and press Start camera again.',
  'وب‌کم باز نشد': 'Webcam did not open',
  'خطای ناشناخته': 'Unknown error',
  'ارتباط با سامانه قطع است': 'Connection to the system is lost',
  'برنامه را باز نگه دارید و صفحه را تازه کنید (F5).': 'Keep the app open and refresh the page (F5).',
  'در حال تأیید…': 'Verifying…',
  'پلاک: {p} — چند فریم دیگر لازم است': 'Plate: {p} — a few more frames needed',
  'پلاک مجاز': 'Allowed plate',
  'پلاک غیرمجاز': 'Denied plate',
  'پلاک ثبت‌نشده': 'Unregistered plate',
  'این پلاک در سامانه نیست.': 'This plate is not in the system.',
  'پلاک خوانده‌شده': 'Read plate',
  'مجاز': 'Allowed',
  'غیرمجاز': 'Denied',
  'ثبت‌نشده': 'Unregistered',
  'تحویل': '—',
  'در این فریم پلاکی دیده نشد — دوربین را کمی نزدیک‌تر یا مقابل خودرو بگیرید':
    'No plate in this frame — point the camera at the vehicle',
  'پلاک دیده شد ولی هنوز واضح نیست — چند لحظه صبر کنید':
    'Plate seen but not clear yet — wait a moment',
  'کادر پلاک خالی بود — دوباره تلاش می‌کنیم': 'Plate box was empty — trying again',
  'پلاک پیدا شد ولی کاراکترها خوانده نشد': 'Plate found but characters unreadable',
  'پلاک ناقص خوانده شد — چند فریم دیگر لازم است': 'Incomplete plate — a few more frames needed',
  'تصویر تار است — دوربین را ثابت نگه دارید': 'Image is blurry — keep the camera steady',
  'در حال ساخت بایگانی…': 'Building archive…',
  'بایگانی ساخته شد': 'Archive built',
  'ساخت بایگانی مشکل داشت': 'Archive build failed',
  'بایگانی ساخته شد: {ev} تردد · {pl} پلاک · {dy} روز · فایل Excel و پوشه‌های عکس آماده است':
    'Archive built: {ev} entries · {pl} plates · {dy} days · Excel file and photo folders are ready',
  'ساخت بایگانی مشکل داشت: {e}': 'Archive build failed: {e}',
  'ساخت بایگانی ممکن نشد': 'Could not build archive',
  'نتیجه {n} ثانیه روی صفحه می‌ماند': 'Result stays on screen for {n} seconds',
  'آمادهٔ خودروی بعدی': 'Ready for the next vehicle',
  'خطای موتور تشخیص': 'Engine error',
  'سامانه وصل': 'System connected',
  'سامانه قطع': 'System offline',
  'تمام‌صفحه در این مرورگر ممکن نشد': 'Fullscreen is not available in this browser',
  'اول پلاک خوانده شود': 'Read a plate first',
  'عکس ذخیره شد': 'Photo saved',
  'در حال ارسال…': 'Sending…',
  'ذخیرهٔ عکس ممکن نشد': 'Could not save photo',
  'باز': 'Open',
  'بسته': 'Closed',
  'در حال بازشدن': 'Opening',
  'در حال بسته‌شدن': 'Closing',
  'نامشخص': 'Unknown',
  'باز کردن': 'Open',
  'بستن راهبند': 'Close',
  'توقف': 'Stop',
  'بدون ارتباط با رابط راهبند': 'No connection to barrier interface',
  'فرمان بازشدن راهبند ارسال شد': 'Barrier open command sent',
  'فرمان بستن راهبند ارسال شد': 'Barrier close command sent',
  'فرمان توقف راهبند ارسال شد': 'Barrier stop command sent',
  'فرمان راهبند ارسال نشد': 'Barrier command not sent',
  '▶ پخش': '▶ Play',
  'صدا ذخیره شد.': 'Sound saved.',
  'ذخیرهٔ صدا ممکن نشد': 'Could not save sound',
  'صدای {label}': 'Sound: {label}',
  'بیپ کوتاه': 'Short beep', 'زنگ ملایم': 'Soft chime', 'دینگ': 'Ding', 'بل': 'Bell',
  'چند نت شاد': 'Happy notes', 'صعودی': 'Rising', 'ملایم': 'Soft', 'روشن و شاد': 'Bright',
  'دو دینگ': 'Double ding', 'وزوز': 'Buzz', 'بم': 'Low tone', 'دو وزوز': 'Double buzz',
  'وزوز کشیده': 'Long buzz', 'نزولی': 'Falling', 'آژیر دوگانه': 'Dual siren',
  'وزوز یکنواخت': 'Flat buzz', 'کوتاه و تند': 'Short and fast', 'آژیر': 'Siren',
  'سه‌تایی': 'Triple', 'سه بیپ': 'Three beeps', 'تپش': 'Pulse', 'هشدار دوگانه': 'Double alert',
  'زنگ هشدار': 'Alarm chime', 'ووپ': 'Whoop', 'تق‌تق': 'Knock',
  'پلاک کپی شد': 'Plate copied',
  'کپی نشد — دستی انتخاب کنید': 'Copy failed — select it manually',
  'تصویری برای این پلاک ذخیره نشده است': 'No image saved for this plate',
  'نمایش پاک شد — اطلاعات دیتابیس دست‌نخورده است': 'Display cleared — database data is untouched',

  /* پنجرهٔ ظاهر و ترجیحات */
  'ظاهر و ترجیحات': 'Appearance & Preferences',
  'تم': 'Theme',
  'روشن': 'Light',
  'تیره': 'Dark',
  'خودکار': 'Auto (system)',
  'رنگ اصلی': 'Accent color',
  'رنگ پس‌زمینه': 'Background color',
  'زبان': 'Language',
  'فارسی': 'فارسی (Persian)',
  'English': 'English',
  'اندازهٔ فونت': 'Font size',
  'کوچک': 'Small',
  'متوسط': 'Medium',
  'بزرگ': 'Large',
  'انیمیشن‌ها': 'Animations',
  'شفافیت پنل‌ها': 'Panel opacity',
  'بازگردانی به پیش‌فرض': 'Reset to defaults',
  'تنظیمات ظاهری ذخیره شد': 'Appearance saved',
  'تنظیمات ظاهری به حالت پیش‌فرض برگشت': 'Appearance reset to defaults',
  'زبان تغییر کرد': 'Language changed',
  'پیش‌فرض': 'Default',
  'سرمه‌ای': 'Navy',
  'خاکستری': 'Slate',
  'نعنایی': 'Mint',
  'گرم': 'Warm',
  'صورتی': 'Rose',
  'آبی': 'Blue',
  'سبز': 'Green',
  'بنفش': 'Purple',
  'فیروزه‌ای': 'Teal',
  'قرمز': 'Red',
  'نارنجی': 'Orange',

  /* راهنما */
  'راهنمای سریع': 'Quick guide',
  '۱. دوربین را از منوی بالا انتخاب کنید و «شروع دوربین» را بزنید.':
    '1. Choose the camera from the menu and press "Start camera".',
  '۲. خودرو را مقابل دوربین نگه دارید تا پلاک خوانده شود.':
    '2. Hold the vehicle in front of the camera until the plate is read.',
  'نتیجه (مجاز / غیرمجاز / ثبت‌نشده) و پلاک روی صفحه نمایش داده می‌شود.':
    'The result (allowed / denied / unregistered) and the plate appear on screen.',
  'پاک‌سازی نمایش فقط صفحه را پاک می‌کند و اطلاعات دیتابیس حذف نمی‌شود.':
    'Clear display only clears the screen; database data is not deleted.',
  'میانبرهای صفحه‌کلید': 'Keyboard shortcuts',
  'تغییر زبان': 'Change language',
  'تغییر تم': 'Change theme',
  'کپی آخرین پلاک': 'Copy last plate',
  'نسخهٔ نرم‌افزار': 'Software version',

  /* v1.24.0 — تم‌های آماده، شخصی‌سازی و حالت دوم */
  'کلاسیک': 'Classic',
  'مدرن': 'Modern',
  'حالت نمایش': 'Display mode',
  'تم آماده': 'Preset theme',
  'اقیانوس': 'Ocean',
  'غروب': 'Sunset',
  'زمرد': 'Emerald',
  'نئون': 'Neon',
  'شیشه‌ای': 'Glass',
  'کاغذی': 'Paper',
  'رنگ سفارشی': 'Custom color',
  'انتخاب رنگ دلخواه': 'Pick a custom color',
  'شکل گوشه‌ها': 'Corner shape',
  'تیز': 'Sharp',
  'نرم': 'Soft',
  'گرد': 'Round',
  'طرح پس‌زمینه': 'Background pattern',
  'ساده': 'Plain',
  'شبکه': 'Grid',
  'نقطه‌ای': 'Dots',
  'درخشش': 'Glow',
  'حالت اول': 'Mode 1',
  'حالت دوم': 'Mode 2',
  'حالت اول فعال شد': 'Mode 1 is on',
  'حالت دوم فعال شد': 'Mode 2 is on',
  'نمای مدرن و حرفه‌ای': 'Modern professional view',
  'بازگشت به نمای کلاسیک': 'Back to classic view',
  'تغییر حالت نمایش': 'Switch display mode',

  /* v1.24.0 — جست‌وجوی سریع پلاک در تاریخچه */
  'جست‌وجوی پلاک': 'Plate search',
  'جست‌وجوی سریع پلاک': 'Quick plate search',
  'بخشی از پلاک را بنویسید…': 'Type part of the plate…',
  'جست‌وجو': 'Search',
  'حداقل ۲ رقم یا حرف از پلاک را وارد کنید': 'Enter at least 2 digits or letters of the plate',
  'در حال جست‌وجو…': 'Searching…',
  'سابقه‌ای پیدا نشد': 'No records found',
  '{n} سابقه پیدا شد': '{n} records found',
  'جست‌وجو ممکن نشد': 'Search failed',
  'مالک': 'Owner',
  'واحد': 'Unit',
  'نام مالک': 'Owner name',
  'شماره واحد': 'Unit number',
  'وضعیت مجوز': 'Permit status',
  'ورود': 'Entry',
  'خروج': 'Exit',
  'منقضی': 'Expired',
  'مسدود': 'Blocked',
  'بدون مجوز': 'No permit',
  'ساکن': 'Resident',
  'مهمان': 'Guest',
  'خدماتی': 'Service',
  'موقت': 'Temporary',

  /* v1.25.0 — حالت سوم طراحی (داشبورد تیرهٔ شیشه‌ای) */
  'حالت سوم': 'Mode 3',
  'حالت سوم فعال شد': 'Mode 3 is on',
  'نمای جدید داشبورد': 'New dashboard design',
  'کاربر مدیر': 'Admin user',
  'کاربر': 'User',
  'داشبورد': 'Dashboard',
  'گزارش‌ها': 'Reports',
  'تنظیمات': 'Settings',
  'تنظیمات ظاهر': 'Appearance settings',
  'دوربین خروجی': 'Exit camera',
  'دوربین ورودی': 'Entry camera',
  'آنلاین': 'Online',
  'آفلاین': 'Offline',
  'سامانه فعال': 'System active',
  'سامانه غیرفعال': 'System inactive',
  'مالک خودرو': 'Vehicle owner',
  'تلفن': 'Phone',
  'اطمینان': 'Confidence',
  'تأیید تشخیص': 'Recognized',
  'در حال تشخیص…': 'Recognizing…',
  'در انتظار پلاک…': 'Waiting for plate…',
  'بدون عکس': 'No photo',
  'بدون مالک': 'No owner',
  'کل تردد امروز': "Today's total traffic",
  'ورود مجاز': 'Allowed entries',
  'آخرین زمان ثبت تردد': 'Last traffic time',
  'تاریخچه ترددها': 'Traffic history',
  'ردیف': 'Row',
  'ساعت': 'Time',
  'نوع تردد': 'Traffic type',
  'شماره پلاک': 'Plate number',
  'تصویر خودرو': 'Vehicle image',
  'ورودی': 'Entry',
  'خروجی': 'Exit',
  'ورود موفق': 'Entry successful',
  'خروج موفق': 'Exit successful',
  'ورود ناموفق': 'Entry denied',
  'خروج ناموفق': 'Exit denied',
  'تردد غیرمجاز': 'Unauthorized traffic',
  'ثبت‌نشده در سامانه': 'Not registered in the system',
  'دوربین آماده است': 'Camera is ready',
  'جست‌وجو در تاریخچه': 'Search history',
  'باز کردن منوی کاربر': 'Open user menu',
  /* v1.26.0 — حالت چهارم طراحی (داشبورد سادهٔ مدرن) */
  'حالت چهارم': 'Mode 4',
  'حالت چهارم فعال شد': 'Mode 4 is on',
  'نمای سادهٔ مدرن': 'Simple modern dashboard',
  'پلاک‌خوان هوشمند': 'Smart Plate Reader',
  'اعلان‌ها': 'Notifications',
  'دوربین شماره یک': 'Camera 1',
  'دوربین شماره دوم': 'Camera 2',
  'دوربین ثبت‌کننده': 'Recording camera',
  'تاریخ و ساعت': 'Date and time',
  'وضعیت تردد': 'Traffic status',
  'تعداد کل ترددها': 'Total traffic',
  'پلاک‌های مجاز': 'Allowed plates',
  'پلاک‌های غیرمجاز': 'Denied plates',
  'پلاک‌های ثبت‌نشده': 'Unregistered plates',
  'تردد دوربین اول': 'Camera 1 traffic',
  'تردد دوربین دوم': 'Camera 2 traffic',
  'مدل خودرو': 'Vehicle model',
  'رنگ خودرو': 'Vehicle color',
  'وضعیت ثبت پلاک': 'Plate registration',
  'ثبت‌شده': 'Registered',
  'در انتظار تشخیص…': 'Waiting for detection…',
  'اعلان تازه‌ای نیست': 'No new notifications',
};

/* tr('متن فارسی') → انگلیسی وقتی زبان انگلیسی است */
function tr(s) {
  if (ezLang() !== 'en') return s;
  const k = String(s ?? '');
  return Object.prototype.hasOwnProperty.call(AP_EN, k) ? AP_EN[k] : k;
}

/* جای‌گذاری متغیرهای {x} در متن ترجمه‌شده */
function trFill(s, vars) {
  let out = tr(s);
  if (vars) for (const k of Object.keys(vars)) out = out.split('{' + k + '}').join(String(vars[k]));
  return out;
}

/* زمان: شمسی در فارسی، میلادی در انگلیسی */
function ezFmtTime(t) {
  const d = new Date(String(t ?? '').replace(' ', 'T'));
  if (isNaN(d)) return String(t ?? '');
  if (ezLang() !== 'en') return fmtTime(t);
  const p = (n) => String(n).padStart(2, '0');
  const h = d.getHours();
  const h12 = h % 12 || 12;
  return `${p(d.getMonth() + 1)}/${p(d.getDate())}/${d.getFullYear()} · ${p(h12)}:${p(d.getMinutes())} ${h >= 12 ? 'PM' : 'AM'}`;
}

/* برچسب وضعیت (۱/۰/۲) بر اساس زبان */
function ezStatusLabel(status_) {
  const map = { 1: 'مجاز', 0: 'غیرمجاز', 2: 'ثبت‌نشده' };
  return tr(map[status_] || '—');
}

/* ساعت و تاریخ هدر بر اساس زبان */
function ezFmtClock(now) {
  const en = ezLang() === 'en';
  try {
    const fmtT = new Intl.DateTimeFormat(en ? 'en-GB' : 'fa-IR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    const fmtD = new Intl.DateTimeFormat(en ? 'en-US' : 'fa-IR', { weekday: 'long', day: '2-digit', month: '2-digit', year: 'numeric' });
    return { t: fmtT.format(now), d: fmtD.format(now) };
  } catch {
    const p = (n) => String(n).padStart(2, '0');
    return { t: `${p(now.getHours())}:${p(now.getMinutes())}:${p(now.getSeconds())}`, d: now.toDateString() };
  }
}

/* ───────────────────────────── اعمال ظاهر ───────────────────────────── */
const ezApMedia = (window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null);

function ezApResolvedTheme() {
  if (ezApState.theme === 'auto') return ezApMedia && ezApMedia.matches ? 'dark' : 'light';
  return ezApState.theme;
}

function ezApShade(hex, f) {
  try {
    const n = parseInt(hex.slice(1), 16);
    const ch = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => Math.max(0, Math.min(255, Math.round(v * f))));
    return '#' + ch.map((v) => v.toString(16).padStart(2, '0')).join('');
  } catch { return hex; }
}

function ezApApply() {
  const body = document.body;
  if (!body || !body.classList.contains('simple')) return;
  const root = document.documentElement;
  const skin = EZ_SKINS[ezApState.skin] || EZ_SKINS.classic;
  body.dataset.ezTheme = skin.dark === true ? 'dark' : skin.dark === false ? 'light' : ezApResolvedTheme();
  body.dataset.ezSkin = ezApState.skin;
  body.dataset.ezBg = ezApState.bg;
  body.dataset.ezRadius = ezApState.radius;
  body.dataset.ezPattern = ezApState.pattern;
  body.dataset.ezLayout = ezApState.layout;
  body.classList.toggle('ez-modern', ezApState.layout === 'modern');
  body.classList.toggle('ez-design3', ezApState.layout === 'design3');
  body.classList.toggle('ez-design4', ezApState.layout === 'design4');
  body.dataset.ezAnim = ezApState.anim ? 'on' : 'off';
  root.dataset.ezFont = ezApState.font;
  root.style.fontSize = ezApState.font === 'sm' ? '14px' : ezApState.font === 'lg' ? '18px' : '16px';
  const custom = ezApState.accent === 'custom' && EZ_HEX.test(ezApState.customAccent || '');
  const acc = custom
    ? { c: ezApState.customAccent, c2: ezApShade(ezApState.customAccent, 0.72) }
    : (EZ_ACCENTS[ezApState.accent] || EZ_ACCENTS.blue);
  body.style.setProperty('--brand', acc.c);
  body.style.setProperty('--brand-2', acc.c2);
  const op = Math.min(100, Math.max(60, Number(ezApState.opacity) || 100));
  body.style.setProperty('--ez-panel-op', String(op / 100));
  root.dir = ezLang() === 'fa' ? 'rtl' : 'ltr';
  root.lang = ezLang();
  document.title = tr('ایران LPR — حالت ساده');
}

function ezApI18n() {
  document.querySelectorAll('[data-i18n]').forEach((el) => { el.textContent = tr(el.dataset.i18n); });
  document.querySelectorAll('[data-i18n-title]').forEach((el) => { el.setAttribute('title', tr(el.dataset.i18nTitle)); });
  document.querySelectorAll('[data-i18n-aria]').forEach((el) => { el.setAttribute('aria-label', tr(el.dataset.i18nAria)); });
  document.querySelectorAll('[data-i18n-alt]').forEach((el) => { el.setAttribute('alt', tr(el.dataset.i18nAlt)); });
  document.querySelectorAll('[data-i18n-ph]').forEach((el) => { el.setAttribute('placeholder', tr(el.dataset.i18nPh)); });
}

if (ezApMedia) {
  const onMq = () => { if (ezApState.theme === 'auto') ezApApply(); };
  if (ezApMedia.addEventListener) ezApMedia.addEventListener('change', onMq);
  else if (ezApMedia.addListener) ezApMedia.addListener(onMq);
}

/* ───────────────────────────── پنجره‌ها ───────────────────────────── */
const ezApListeners = [];
function ezApNotify(key) {
  for (const fn of ezApListeners) {
    try { fn(key); } catch { /* ignore */ }
  }
}

function ezApEnsureDialogs() {
  if ($('#apDlg')) return;
  const wrap = document.createElement('div');
  wrap.innerHTML = `
    <div class="ap-scrim hidden" id="apScrim"></div>
    <section class="ap-dlg hidden" id="apDlg" role="dialog" aria-modal="true" aria-labelledby="apTitle">
      <div class="ap-head">
        <div class="ap-title" id="apTitle"></div>
        <button class="ap-close" id="apClose" type="button" aria-label="close">✕</button>
      </div>
      <div id="apBody"></div>
      <div class="ap-msg" id="apMsg"></div>
    </section>
    <div class="ap-scrim hidden" id="apHelpScrim"></div>
    <section class="ez-help hidden" id="apHelpDlg" role="dialog" aria-modal="true" aria-labelledby="apHelpTitle">
      <div class="ap-head">
        <div class="ap-title" id="apHelpTitle"></div>
        <button class="ap-close" id="apHelpClose" type="button" aria-label="close">✕</button>
      </div>
      <div id="apHelpBody"></div>
    </section>`;
  document.body.appendChild(wrap);
  $('#apClose').addEventListener('click', ezApClose);
  $('#apScrim').addEventListener('click', ezApClose);
  $('#apHelpClose').addEventListener('click', ezApHelpClose);
  $('#apHelpScrim').addEventListener('click', ezApHelpClose);
  $('#apDlg').addEventListener('click', ezApClick);
  $('#apDlg').addEventListener('input', ezApInput);
  $('#apDlg').addEventListener('change', ezApInput);
}

function ezApSeg(group, items, cur) {
  return `<div class="ap-seg" data-ap-group="${group}">` +
    items.map(([v, label]) => `<button type="button" data-ap-val="${esc(v)}" class="${v === cur ? 'on' : ''}">${esc(label)}</button>`).join('') +
    '</div>';
}

function ezApRenderPanel() {
  const body = $('#apBody');
  if (!body) return;
  const s = ezApState;
  const en = ezLang() === 'en';
  const title = $('#apTitle');
  if (title) title.textContent = tr('ظاهر و ترجیحات');
  const accItems = Object.entries(EZ_ACCENTS).map(([k, v]) =>
    `<button type="button" data-ap-val="${k}" class="${k === s.accent ? 'on' : ''}"><i style="background:${v.c}"></i>${esc(en ? v.en : v.fa)}</button>`).join('');
  const bgItems = Object.entries(EZ_BGS).map(([k, v]) => [k, en ? v.en : v.fa]);
  const skinItems = Object.entries(EZ_SKINS).map(([k, v]) =>
    `<button type="button" data-ap-val="${k}" class="ap-skin ${k === s.skin ? 'on' : ''}"><i class="ap-skin-dot skin-${k}"></i>${esc(en ? v.en : v.fa)}</button>`).join('');
  const curCustom = EZ_HEX.test(s.customAccent || '') ? s.customAccent : '#6c8cff';
  body.innerHTML = `
    <div class="ap-field"><label>${esc(tr('تم آماده'))}</label><div class="ap-swatches ap-skins" data-ap-group="skin">${skinItems}</div></div>
    <div class="ap-field"><label>${esc(tr('حالت نمایش'))}</label>${ezApSeg('layout', [['classic', tr('حالت اول')], ['modern', tr('حالت دوم')], ['design3', tr('حالت سوم')], ['design4', tr('حالت چهارم')]], s.layout)}</div>
    <div class="ap-field"><label>${esc(tr('تم'))}</label>${ezApSeg('theme', [['light', tr('روشن')], ['dark', tr('تیره')], ['auto', tr('خودکار')]], s.theme)}</div>
    <div class="ap-field"><label>${esc(tr('رنگ اصلی'))}</label><div class="ap-swatches" data-ap-group="accent">${accItems}<button type="button" data-ap-val="custom" class="${s.accent === 'custom' ? 'on' : ''}"><i style="background:${curCustom}"></i>${esc(tr('رنگ سفارشی'))}</button></div>
      <div class="ap-color-row"><label for="apAccentCustom">${esc(tr('انتخاب رنگ دلخواه'))}</label><input type="color" id="apAccentCustom" value="${esc(curCustom)}"></div></div>
    <div class="ap-field"><label>${esc(tr('رنگ پس‌زمینه'))}</label>${ezApSeg('bg', bgItems, s.bg)}</div>
    <div class="ap-field"><label>${esc(tr('طرح پس‌زمینه'))}</label>${ezApSeg('pattern', Object.entries(EZ_PATTERNS).map(([k, v]) => [k, en ? v.en : v.fa]), s.pattern)}</div>
    <div class="ap-field"><label>${esc(tr('شکل گوشه‌ها'))}</label>${ezApSeg('radius', Object.entries(EZ_RADII).map(([k, v]) => [k, en ? v.en : v.fa]), s.radius)}</div>
    <div class="ap-field"><label>${esc(tr('زبان'))}</label>${ezApSeg('lang', [['fa', 'فارسی'], ['en', 'English']], s.lang)}</div>
    <div class="ap-field"><label>${esc(tr('اندازهٔ فونت'))}</label>${ezApSeg('font', [['sm', tr('کوچک')], ['md', tr('متوسط')], ['lg', tr('بزرگ')]], s.font)}</div>
    <div class="ap-field ap-row"><label>${esc(tr('انیمیشن‌ها'))}</label><label class="ap-switch"><input type="checkbox" id="apAnim" ${s.anim ? 'checked' : ''}><i></i></label></div>
    <div class="ap-field"><label><span>${esc(tr('شفافیت پنل‌ها'))}</span><span class="ap-opval" id="apOpVal">${ezNum(s.opacity)}%</span></label><input type="range" id="apOp" min="60" max="100" step="1" value="${s.opacity}"></div>
    <button class="btn ghost ap-reset" id="apReset" type="button">${esc(tr('بازگردانی به پیش‌فرض'))}</button>`;
  const msg = $('#apMsg');
  if (msg) msg.textContent = '';
}

function ezApSetMsg(text) {
  const msg = $('#apMsg');
  if (msg) msg.textContent = text || '';
}

function ezApClick(e) {
  const reset = e.target.closest('#apReset');
  if (reset) {
    ezApState = { ...EZ_AP_DEFAULTS };
    ezApSave(); ezApApply();
    ezApRenderPanel();
    ezApSetMsg(tr('تنظیمات ظاهری به حالت پیش‌فرض برگشت'));
    ezApNotify('reset');
    return;
  }
  const btn = e.target.closest('[data-ap-group] [data-ap-val]');
  if (!btn) return;
  const grp = btn.closest('[data-ap-group]');
  if (!grp) return;
  const group = grp.dataset.apGroup;
  const val = btn.dataset.apVal;
  const key = ['theme', 'accent', 'bg', 'lang', 'font', 'skin', 'radius', 'pattern', 'layout'].includes(group) ? group : '';
  if (!key) return;
  ezApState[key] = val;
  if (key === 'skin') {
    const sk = EZ_SKINS[val];
    if (sk && sk.accent) ezApState.accent = sk.accent;
  }
  if (key === 'accent' && val === 'custom' && !EZ_HEX.test(ezApState.customAccent || '')) {
    ezApState.customAccent = '#6c8cff';
  }
  ezApSave();
  ezApApply();
  ezApRenderPanel();
  if (key === 'lang') ezApSetMsg(tr('زبان تغییر کرد'));
  else ezApSetMsg(tr('تنظیمات ظاهری ذخیره شد'));
  ezApNotify(key);
}

function ezApInput(e) {
  const t = e.target;
  if (!t) return;
  if (t.id === 'apAnim') {
    ezApState.anim = !!t.checked;
    ezApSave(); ezApApply();
    ezApSetMsg(tr('تنظیمات ظاهری ذخیره شد'));
    ezApNotify('anim');
  } else if (t.id === 'apOp') {
    ezApState.opacity = Math.min(100, Math.max(60, Number(t.value) || 100));
    const v = $('#apOpVal');
    if (v) v.textContent = ezNum(ezApState.opacity) + '%';
    ezApSave(); ezApApply();
    ezApNotify('opacity');
  } else if (t.id === 'apAccentCustom') {
    if (!EZ_HEX.test(t.value || '')) return;
    ezApState.customAccent = String(t.value).toLowerCase();
    ezApState.accent = 'custom';
    ezApSave(); ezApApply();
    ezApSetMsg(tr('تنظیمات ظاهری ذخیره شد'));
    ezApNotify('accent');
  }
}

function ezApOpen() {
  ezApEnsureDialogs();
  ezApRenderPanel();
  ezApSetMsg('');
  $('#apDlg')?.classList.remove('hidden');
  $('#apScrim')?.classList.remove('hidden');
}
function ezApClose() {
  $('#apDlg')?.classList.add('hidden');
  $('#apScrim')?.classList.add('hidden');
}

function ezApHelpOpen() {
  ezApEnsureDialogs();
  const title = $('#apHelpTitle');
  if (title) title.textContent = tr('راهنما');
  const body = $('#apHelpBody');
  if (body) {
    body.innerHTML = `
      <p>${esc(tr('راهنمای سریع'))}</p>
      <ul>
        <li>${esc(tr('۱. دوربین را از منوی بالا انتخاب کنید و «شروع دوربین» را بزنید.'))}</li>
        <li>${esc(tr('۲. خودرو را مقابل دوربین نگه دارید تا پلاک خوانده شود.'))}</li>
        <li>${esc(tr('نتیجه (مجاز / غیرمجاز / ثبت‌نشده) و پلاک روی صفحه نمایش داده می‌شود.'))}</li>
        <li>${esc(tr('پاک‌سازی نمایش فقط صفحه را پاک می‌کند و اطلاعات دیتابیس حذف نمی‌شود.'))}</li>
      </ul>
      <h3>${esc(tr('میانبرهای صفحه‌کلید'))}</h3>
      <p><kbd>F</kbd> ${esc(tr('تمام‌صفحه'))} · <kbd>H</kbd> ${esc(tr('راهنما'))} · <kbd>A</kbd> ${esc(tr('ظاهر و ترجیحات'))} · <kbd>L</kbd> ${esc(tr('تغییر زبان'))} · <kbd>T</kbd> ${esc(tr('تغییر تم'))} · <kbd>M</kbd> ${esc(tr('تغییر حالت نمایش'))} · <kbd>C</kbd> ${esc(tr('کپی آخرین پلاک'))}</p>
      <h3>${esc(tr('نسخهٔ نرم‌افزار'))}</h3>
      <p id="apHelpVer">—</p>`;
    const ver = $('#apHelpVer');
    if (ver) ver.textContent = $('#ezVersion')?.textContent || '—';
  }
  $('#apHelpDlg')?.classList.remove('hidden');
  $('#apHelpScrim')?.classList.remove('hidden');
}
function ezApHelpClose() {
  $('#apHelpDlg')?.classList.add('hidden');
  $('#apHelpScrim')?.classList.add('hidden');
}

function ezApToggleLang() {
  ezApState.lang = ezLang() === 'fa' ? 'en' : 'fa';
  ezApSave(); ezApApply();
  ezApNotify('lang');
}

function ezApCycleTheme() {
  const order = ['dark', 'light', 'auto'];
  const idx = order.indexOf(ezApState.theme);
  ezApState.theme = order[(idx + 1) % order.length];
  ezApSave(); ezApApply();
  ezApNotify('theme');
}

function ezApSyncLangBtn() {
  const b = $('#ezLangBtn');
  if (!b) return;
  b.textContent = ezLang() === 'fa' ? 'EN' : 'فا';
  b.setAttribute('title', tr('تغییر زبان'));
}

function ezApInit() {
  ezApEnsureDialogs();
  ezApI18n();
  ezApApply();
  ezApRenderPanel();
  ezApSyncLangBtn();
}

function ezApOnChange(fn) {
  if (typeof fn === 'function') ezApListeners.push(fn);
}

const EZAppearance = {
  get state() { return ezApState; },
  init: ezApInit,
  apply: ezApApply,
  save: ezApSave,
  i18n: ezApI18n,
  open: ezApOpen,
  close: ezApClose,
  help: ezApHelpOpen,
  helpClose: ezApHelpClose,
  toggleLang: ezApToggleLang,
  cycleTheme: ezApCycleTheme,
  syncLangBtn: ezApSyncLangBtn,
  renderPanel: ezApRenderPanel,
  onChange: ezApOnChange,
};
window.EZAppearance = EZAppearance;

document.addEventListener('DOMContentLoaded', () => {
  if (document.body && document.body.classList.contains('simple')) EZAppearance.init();
});
