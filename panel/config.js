// مرکز کنترل — پیکربندی عمومی (کلید anon است؛ مرز امنیتی = RLS در Supabase)
// این دو مقدار را از Supabase Dashboard → Settings → API کپی کنید
// (همان مقادیری که در cloud.json دستگاه‌ها گذاشته‌اید).
window.PANEL_CONFIG = {
  supabaseUrl: "PATCH-ME",      // مثل: https://xxxxxxxx.supabase.co
  supabaseAnonKey: "PATCH-ME"   // کلید anon (publishable)
};
