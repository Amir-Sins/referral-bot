# راهنمای استقرار: وباپ روی Vercel + ربات روی pella

## معماری نهایی

```
┌─────────────────┐        ┌──────────────────┐        ┌─────────────────┐
│  Vercel         │        │  pella.app       │        │  Turso (libSQL) │
│  FastAPI + SPA  │◄──────►│  ربات (polling)  │◄──────►│  دیتابیس مشترک  │
└─────────────────┘        └──────────────────┘        └─────────────────┘
```

**چرا این تقسیم؟**
- Vercel سرورلس است و فرآیند دائمی (polling ربات) را اجرا نمیکند.
- فایل سیستم Vercel موقتی است؛ SQLite محلی (`data/bot.db`) روی آن پایدار نیست.
- پلتفرم pella فرآیند دائمی اجرا میکند، پس ربات آنجا میماند.
- هر دو به یک دیتابیس ابری Turso متصل میشوند تا آمار و کانفیگها مشترک بماند.

---

## مرحله ۱ — آمادهسازی مخزن Git

```bash
cd referral-bot-final
git init
git add .
git commit -m "ready for deploy"
git remote add origin https://github.com/<USER>/<REPO>.git
git push -u origin main
```

> فایل `.env` و پوشه `data/` در `.gitignore` و `.vercelignore` هستند، پس توکن و دیتابیس محلی آپلود نمیشوند.

---

## مرحله ۲ — ساخت دیتابیس Turso

1. وارد https://turso.tech شوید (پلن رایگان کافی است).
2. CLI را نصب و لاگین کنید:
   ```bash
   curl -sSfL https://get.tur.so/install.sh | bash
   turso auth signup     # یا turso auth login
   ```
3. دیتابیس بسازید و اطلاعات اتصال را بگیرید:
   ```bash
   turso db create referral-app
   turso db show referral-app --url        # libsql://referral-app-xxxx.turso.io
   turso db tokens create referral-app     # توکن دسترسی
   ```
4. اگر قبلاً کاربر/دعوت/کانفیگ ثبت کردهاید، دیتای محلی را منتقل کنید:
   ```bash
   pip install libsql python-dotenv
   TURSO_DATABASE_URL="libsql://..." TURSO_AUTH_TOKEN="..." python migrate_to_turso.py
   ```
   اسکریپت جدولها را میسازد و ردیفها را کپی میکند. اگر دیتای قبلی ندارید، این مرحله را رد کنید (اسکیمای جداول در اولین اجرا ساخته میشود).

---

## مرحله ۳ — استقرار وباپ روی Vercel

1. https://vercel.com/new → **Import Git Repository** → مخزن خود را انتخاب کنید.
2. تنظیمات پروژه:
   - **Framework Preset**: `FastAPI` (خودکار تشخیص داده میشود)
   - **Root Directory**: `.`
   - **Build Command**: خالی بماند (Vercel از `requirements.txt` استفاده میکند)
   - **Output Directory**: خالی بماند
3. در **Environment Variables** این مقادیر را (برای Production) اضافه کنید:

   | کلید | مقدار |
   | --- | --- |
   | `BOT_TOKEN` | توکن ربات از @BotFather |
   | `WEBAPP_URL` | `https://<project>.vercel.app` (بعداً دامنه سفارشی) |
   | `TURSO_DATABASE_URL` | آدرس `libsql://...` |
   | `TURSO_AUTH_TOKEN` | توکن Turso |
   | `ADMIN_IDS` | شناسه عددی ادمین (جدا با ویرگول) |
   | `CHANNEL_ID` | `@channel` یا `-100...` |
   | `CHANNEL_INVITE_LINK` | لینک دعوت چنل (اختیاری) |
   | `BOT_USERNAME` | نام ربات بدون `@` |
   | `REWARD_THRESHOLD` | `5` |
   | `CONFIG_POINTS_COST` | `3` |
   | `CONFIGS_PER_DAY` | `1` |
   | `CONFIG_TRIAL` | `1` |
   | `TRUSTED_HOSTS` | `<project>.vercel.app` |
   | `RUN_BOT` | `0` (مهم: ربات روی Vercel اجرا نشود) |

4. **Deploy** بزنید.
5. تست سریع:
   - `https://<project>.vercel.app/api/health` → `{"status":"ok","bot":true}`
   - `https://<project>.vercel.app/` → صفحه «ورود با تلگرام»
6. (اختیاری) **Settings → Domains** → دامنه خود را اضافه کنید و `WEBAPP_URL` و `TRUSTED_HOSTS` را به دامنه جدید بهروزرسانی کنید، سپس Redeploy.

> نکته: فایل `server.py` در ریشه پروژه نقطه ورود ASGI است و `vercel.json` زمان اجرای تابع را تنظیم میکند. نیازی به تنظیم دستی Build Command نیست.

---

## مرحله ۴ — اجرای ربات روی pella.app

1. https://pella.app/signup → ساخت اکانت → **Create Server** → نوع **Python / Telegram Bot**.
2. روش آپلود:
   - **GitHub Import**: همان مخزن را متصل کنید، یا
   - **File Upload**: پوشه پروژه را آپلود کنید (بهجز `.venv`، `.env`، `data/`).
3. وابستگیها را نصب کنید (در ترمینال pella):
   ```bash
   pip install -r requirements.txt
   ```
4. **Startup Command** را بگذارید:
   ```bash
   python bot_run.py
   ```
   (اگر pella مسیر پایتون مجازی میخواهد: `.venv/bin/python bot_run.py`)
5. Environment Variables را در پنل pella وارد کنید:

   | کلید | مقدار |
   | --- | --- |
   | `BOT_TOKEN` | همان توکن |
   | `WEBAPP_URL` | آدرس Vercel (همان مقدار مرحله ۳) |
   | `TURSO_DATABASE_URL` | همان آدرس |
   | `TURSO_AUTH_TOKEN` | همان توکن |
   | `ADMIN_IDS` | شناسه ادمین |
   | `CHANNEL_ID` | آیدی چنل |
   | `CHANNEL_INVITE_LINK` | لینک دعوت چنل |
   | `BOT_USERNAME` | نام ربات |
   | `RUN_BOT` | `1` |
   | `DB_PATH` | `data/bot.db` (میتوانید خالی بگذارید؛ از دیتابیس ابری استفاده میشود) |

6. سرور را start کنید. در لاگ باید پیام زیر را ببینید:
   ```
   ✅ ربات در حال اجراست ... (Ctrl+C برای توقف)
   Bot @<username> ready
   ```
7. ربات را در چنل **Admin** کنید (برای بررسی عضویت و تایید خودکار درخواستها لازم است).

---

## مرحله ۵ — تنظیمات نهایی تلگرام

1. @BotFather → `/setmenubutton` → **Web App** → آدرس `https://<domain>/`.
   (کد ربات هم بهصورت خودکار وقتی `WEBAPP_URL` معتبر باشد منوی «داشبورد» را تنظیم میکند.)
2. `@BotFather` → `/setcommands` (اختیاری) — لیست دستورات را از `HELP_TEXT` در `app/handlers.py` کپی کنید.
3. با `/start` پیام خوشامدگویی را تست کنید: دکمه **📱 باز کردن وباپ** باید کنار «اشتراک لینک دعوت» دیده شود.
4. روی دکمه بزنید: باید داشبورد با ورود خودکار تلگرام باز شود.
5. با حساب ادمین، تب **مدیریت** → تنظیمات چنل و استخر کانفیگ را چک کنید.

---

## مرحله ۶ — کارهایی که بعد از استقرار باید انجام دهید

### ضروری
- [ ] **پشتیبانگیری**: در Turso پلن پولی را فعال کنید (Point-in-Time Recovery) یا هر روز با `turso db dump` خروجی بگیرید.
- [ ] **چرخاندن توکن ربات**: چون توکن در `.env` و در گفتگوها نمایش داده شده، از @BotFather `/revokeToken` بگیرید و مقدار جدید را در Vercel و pella وارد کنید.
- [ ] **پنل ادمین**: از تب «کانفیگها» لینکهای VPN را وارد کنید؛ بدون استخر، کاربران پیام «موجودی تمام شد» میگیرند.
- [ ] **چنل**: ربات را ادمین کنید و `CHANNEL_ID` را درست وارد کنید، وگرنه دکمه «بررسی عضویت» خطا میدهد.

### امنیت
- [ ] `TRUSTED_HOSTS` را فقط دامنه واقعی خود بگذارید (جلوگیری از Host header attack).
- [ ] `API_DOCS=0` بماند (پیشفرض).
- [ ] توکن Turso را در هیچجا کامیت نکنید؛ فقط در Environment Variables.

### محدودیتها و بهبودها
- [ ] محدودساز نرخ (rate limit) فعلی **درونحافظهای** است؛ روی Vercel هر نمونه کنتور جداگانه دارد. برای سختگیری بیشتر میتوانید آن را بهredis/Upstash منتقل کنید.
- [ ] لاگهای Vercel (Observability) و pella را هفتگی چک کنید.
- [ ] پلن رایگان pella با 100MB RAM است؛ در صورت رشد ربات، به پلن Nano/Mini ارتقا دهید.
- [ ] اگر میخواهید ربات هم webhook شود (بهجای polling)، میتوانید آن را روی Vercel با `/api/webhook` اضافه کنید — فعلاً لازم نیست.

### نگهداری روزمره
- [ ] بررسی `/api/health`
- [ ] بررسی تعداد دعوتهای تاییدشده در پنل ادمین
- [ ] پر کردن مجدد استخر کانفیگ
- [ ] تایید درخواستهای صف انتظار (تب کانفیگها)

---

## عیب‌یابی: گیر کردن روی «در حال ورود با تلگرام...»

اگر وباپ داخل تلگرام باز میشود ولی روی «در حال ورود با حساب تلگرام...» میماند،
یعنی مرورگر `initData` را فرستاده ولی سرور آن را تأیید نکرده است (پاسخ `401`).
صفحه اکنون خطا را نشان میدهد و دکمه «تلاش مجدد» دارد؛ علت را از لاگ سرور بگیرید:

| پیام در لاگ Vercel | علت | رفع |
| --- | --- | --- |
| `امضای initData نامعتبر است` | `BOT_TOKEN` روی Vercel با توکن ربات فعلی فرق دارد (مثلاً بعد از `/revokeToken` فقط روی pella آپدیت شده) | همان توکن دقیق ربات را در Environment Variables هر دو سرویس (Vercel و pella) بگذارید و Vercel را Redeploy کنید |
| `BOT_TOKEN تنظیم نشده` | متغیر محیطی روی سرور وب خالی است | `BOT_TOKEN` را در Vercel اضافه کنید |
| `initData منقضی شده است` | ساعت سرور اشتباه است یا `INIT_DATA_MAX_AGE` خیلی کوچک تنظیم شده | ساعت سرور را درست کنید یا `INIT_DATA_MAX_AGE` را مثلاً `86400` بگذارید |
| پیام «سرور وب پاسخ نداد» / پاسخ `Invalid host header` | دامنهای که از تلگرام باز میشود در `TRUSTED_HOSTS` نیست (مثلاً دامنه سفارشی اضافه شده و آپدیت نشده) | دامنه واقعی را در `TRUSTED_HOSTS` بگذارید (چند دامنه با ویرگول جدا شوند) و Redeploy کنید |

برای چک سریع: `/api/health` باید `{"status":"ok","bot":true}` برگرداند؛ اگر `bot:false` است
یعنی توکن روی سرور وب خالی است. پس از اصلاح توکن، وباپ را در تلگرام ببندید و دوباره باز کنید.
