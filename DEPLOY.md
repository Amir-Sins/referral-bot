# راهنمای استقرار: وباپ روی Vercel + ربات روی pella

## معماری نهایی

```
┌─────────────────┐        ┌──────────────────┐        ┌─────────────────┐
│  Vercel         │        │  pella.app       │        │  PostgreSQL         │
│  FastAPI + SPA  │◄──────►│  ربات (polling)  │◄──────►│  دیتابیس مشترک  │
└─────────────────┘        └──────────────────┘        └─────────────────┘
```

**چرا این تقسیم؟**
- Vercel سرورلس است و فرآیند دائمی (polling ربات) را اجرا نمیکند.
- فایل سیستم Vercel موقتی است؛ SQLite محلی (`data/bot.db`) روی آن پایدار نیست.
- پلتفرم pella فرآیند دائمی اجرا میکند، پس ربات آنجا میماند.
- هر دو به یک دیتابیس PostgreSQL متصل میشوند تا آمار و کانفیگها مشترک بماند.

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

## مرحله ۲ — ساخت دیتابیس PostgreSQL

1. یک دیتابیس PostgreSQL ابری بسازید (مثلاً Neon، Supabase یا هر ارائهدهندهٔ دیگری).
2. آدرس اتصال را بگیرید: `postgresql://user:password@host:5432/dbname`.
3. نیازی به ساخت دستی جدولها نیست؛ جدولها در اولین اجرا ساخته میشوند.
4. اگر از دیتابیس محلی SQLite دیتای قبلی دارید، مرحلهٔ ۷ (پایین) را ببینید.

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
    | `DATABASE_URL` | `postgresql://user:password@host:5432/db` |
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
    | `DATABASE_URL` | `postgresql://user:password@host:5432/db` |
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
- [ ] **پشتیبانگیری**: در PostgreSQL پشتیبانگیری خودکار را فعال کنید (Point-in-Time Recovery) یا هر روز با `pg_dump` خروجی بگیرید.
- [ ] **چرخاندن توکن ربات**: چون توکن در `.env` و در گفتگوها نمایش داده شده، از @BotFather `/revokeToken` بگیرید و مقدار جدید را در Vercel و pella وارد کنید.
- [ ] **پنل ادمین**: از تب «کانفیگها» لینکهای VPN را وارد کنید؛ بدون استخر، کاربران پیام «موجودی تمام شد» میگیرند.
- [ ] **چنل**: ربات را ادمین کنید و `CHANNEL_ID` را درست وارد کنید، وگرنه دکمه «بررسی عضویت» خطا میدهد.

### امنیت
- [ ] `TRUSTED_HOSTS` را فقط دامنه واقعی خود بگذارید (جلوگیری از Host header attack).
- [ ] `API_DOCS=0` بماند (پیشفرض).
- [ ] رمز دیتابیس PostgreSQL را در هیچجا کامیت نکنید؛ فقط در Environment Variables.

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


---

## مرحله ۷ — مهاجرت و نگهداری PostgreSQL

پس از migrate کامل به PostgreSQL، متغیرها را در **هر دو** سرویس (Vercel و pella) یکسان بگذارید:

| کلید | مقدار |
| --- | --- |
| `DATABASE_URL` | `postgresql://user:password@host:5432/db` (همان مقدار در Vercel و pella) |
| `CHANNELS_JSON` | لیست چنلها با `chat_id`، `name` و `invite_link` |

نکات:

- `psycopg[binary]>=3.1` به `requirements.txt` اضافه شده است.
- جدولها بهصورت خودکار در اولین اجرا ساخته میشوند (`SKIP_DB_INIT=0` بماند).
- برای انتقال دیتای قبلی از Turso، از `migrate_to_postgres.py` با `SOURCE_TURSO_*` (یکبار، با نصب موقت libsql) استفاده کنید.
- چنلها را میشود از پنل وب (تب مدیریت → چنلها) هم ویرایش کرد؛ مقدار دیتابیس بر `CHANNELS_JSON` مقدم است.


---

## معماری امن لحظهای (Bot ⇄ WebApp ⇄ PostgreSQL)

### جریان داده (Data Flow)

```
   Telegram Updates                     Telegram WebApp (initData امضاشده)
          │                                          │
          ▼                                          ▼
   python-telegram-bot                       FastAPI (REST + SSE)
   (هندلرها / اعتبارسنجی)                    (/api/* + /api/events)
          │                                          │
          ├──────► shared PostgreSQL ◄───────────────┤
          │        (users / referrals / events /      │
          │         chat_placements / nonces)          │
          │                                          │
                 └── event_poller ◄──── events(source='web') ┘
```

- **منبع حقیقت واحد** دیتابیس مشترک است (`DATABASE_URL`)؛ ربات و وباپ هیچ وضعیت بحرانی را فقط در حافظه نگه نمیدارند.
- **رویدادها** در جدول append-only `events` نوشته میشوند. وباپ از طریق SSE (`GET /api/events`) و ربات از طریق `event_poller` بلافاصله دریافت میکنند.
- **وبهوک امن** `POST /api/telegram/webhook/{WEBHOOK_SECRET}` و بررسی `X-Telegram-Bot-Api-Secret-Token` آپدیتها را به باس رویداد میفرستد و ربات آنها را پردازش میکند (جایگزین polling در استقرار serverless).

### طراحی امنیت

| سازوکار | پیادهسازی |
| --- | --- |
| احراز هویت وباپ | بررسی HMAC-SHA256ای `initData` تلگرام + محدودیت عمر (`INIT_DATA_MAX_AGE`) |
| توکن لحظهای SSE | JWT مانند HS256 با `exp` (۶۰ ثانیه) + `nonce` یکبارمصرف — `app/security.py` |
| امضای درخواست داخلی | `X-Signature: v1=<ts>.<nonce>.<sig>` بر اساس `method\npath\nsha256(body)\nts\nnonce` |
| جلوگیری از Replay | جدول `nonces` با کلید یکتا و انقضاء؛ توکن/امضا دوبار پذیرفته نمیشود |
| وبهوک | Secret Token در مسیر و در هدر، مقایسه با `hmac.compare_digest` |
| جلوگیری از تقلب رفرال | `register_referral` اتمیک، فقط بار اول (`verified_at IS NULL`)، UNIQUE روی `referred_id`، تعیین pending referrer تنها قبل از تایید |
| Race condition | تراکنش + `BEGIN IMMEDIATE` در SQLite و conditional UPDATE در PostgreSQL |
| Rate limiting | `/api/reward/claim`، `/api/membership/confirm`، `/api/realtime/token` و وبهوک |
| لاگینگ | logger ساختاریافته، بدون ثبت توکن/امضا؛ خطاها به `.debug()` هدایت میشوند |

### متغیرهای محیطی امنیتی جدید

| متغیر | توضیح |
| --- | --- |
| `WEBHOOK_SECRET` | secret وبهوک تلگرام (`/setWebhook?secret_token=...`)؛ خالی = مشتقشده از BOT_TOKEN |
| `INTERNAL_API_SECRET` | کلید امضای درخواستهای داخلی؛ خالی = مشتقشده از BOT_TOKEN |
| `DATABASE_URL` | دیتابیس PostgreSQL مشترک (الزامی در production) |

### هندلرهای گروه/کانال

- `my_chat_member`: هنگام اضافهشدن ربات، پیام «ربات با موفقیت اضافه شد» + دکمهٔ «ربات را مدیریت کنید» (لینک `?startgroup=promote_<chat_id>` / `?startchannel=...`). هنگام اdmینشدن، **همان پیام** ویرایش و دکمه حذف میشود.
- `new_chat_members`: خوشآمدگویی + «درباره ربات» + دکمهٔ «رفتن به ربات». اگر اضافهکننده مالک (creator) گروه/کانال باشد، لینک شامل `?start=<REF_CODE_OWNER>` است و رفرال به مالک ثبت میشود؛ در غیر این صورت لینک ساده ربات.
- وضعیت مالکیت، شناسه چت، اضافهکننده و رفرال در `chat_placements` / `welcome_log` / `users.pending_referrer_id` ثبت میشود.

### راهاندازی و تست

```bash
pip install -r requirements.txt
python run.py            # ربات (polling) + وباپ + SSE
python -m pytest -q      # 71 تست
```

سناریوهای کلیدی تست:
- توکن SSE معتبر/دستکاریشده/تکراری (replay)، امضای داخلی معتبر/تکراری.
- وبهوک با secret اشتباه رد میشود و با secret درست رویداد `telegram_update` منتشر میکند.
- اضافه کردن ربات → دکمهٔ مدیریت؛ اdmینشدن → ویرایش همان پیام و حذف دکمه.
- عضو جدید: لینک رفرال مالک در صورت مالکیت، لینک ساده در غیر آن، جلوگیری از خوشآمدگویی تکراری.
- مراحل قبل: گیت عضویت، دکمهٔ سبز/قرمز ۳ ثانیهای، ثبت بار اول رفرال و پیام «+1 امتیاز».

برای وبهوک در production:
```bash
curl -X POST "https://api.telegram.org/bot<BOT_TOKEN>/setWebhook" \
  -d "url=https://<domain>/api/telegram/webhook/<WEBHOOK_SECRET>" \
  -d "secret_token=<WEBHOOK_SECRET>" \
  -d "allowed_updates=["message","callback_query","my_chat_member","chat_member","chat_join_request"]"
```
و `RUN_BOT=0` روی Vercel (ربات رویدادها را از باس مشترک مصرف میکند).


---

## لایه سرویس مشترک و قواعد جدید (نسخهٔ نهایی)

- **یک منبع حقیقت:** تمام قواعد رفرال/اعتبارسنجی/پاداش در `app/services.py`. ربات و وباپ هر دو از کلاینتهای این لایهاند؛ منطق تجاری تکرار نمیشود.
- **مدل کاربر:** یک رکورد یکتا per `telegram_id` در `users`؛ وبiap همان رکورد را میبیند.
- **امنیت:** `initData` حداکثر ۵ دقیقه معتبر است (`INIT_DATA_MAX_AGE=300`)؛ توکن SSE و امضای داخلی یکبارمصرفاند (`nonces`). وبهوک با `WEBHOOK_SECRET` و هدر secret token محافظت میشود.
- **Idempotency:** `update_id` تلگرام و `Idempotency-Key` وباپ یکبار پذیرفته میشوند؛ تکرار webhook/کلیک اثری ندارد.
- **وضعیت کاربر:** `new → pending → validated → credited → config_delivered` با timestamp در `users.state` و رویداد در `events_outbox` (`events`).
- **membership_checks:** نتیجهٔ هر بررسی عضویت سمت سرور با زمان ثبت میشود؛ به کلاینت اعتماد نمیشود.
- **خوشآمدگویی گروه:** متن معرفی از تنظیمات دیتابیس خوانده میشود (`/api/admin/settings` → `group_welcome_text`)؛ نام کاربر با `first_name` و سپس `username` fallback و HTML escape میشود. حداکثر یک خوشآمد به ازای `(chat_id, user_id)`.
- **لینک رفرال مالک:** `https://t.me/<bot>?start=ref_<REF_CODE>`؛ `/start` پیشوند `ref_` را میپذیرد. مالکیت در `chat_placements` ثبت و با رویداد `chat_member` (creator جدید) بهروزرسانی میشود.
- **لینک مدیریت ربات:** برای چت با username → `https://t.me/<chat_username>`؛ برای چت بدون username → deep link همان چت با `?startgroup=promote_<chat_id>` / `?startchannel=...`.
- **Retry:** خطاهای ارسال (429/flood/-blocked) در `retry_queue` با backoff نمایی و حداکثر ۶ تلاش قرار میگیرند؛ حلقهٔ بیپایان وجود ندارد.
- **تخصیص کانفیگ:** در PostgreSQL با `SELECT ... FOR UPDATE SKIP LOCKED` و UPDATE مشروط، یک کانفیگ هرگز دو بار تخصیص نمییابد.

### اسکریپت وبهوک و OpenAPI

```bash
python set_webhook.py https://your-domain.example   # secret_token را تنظیم میکند
# مستندات API: /api/docs (API_DOCS=1)
```

### تستهای معیار پذیرش

```bash
python -m pytest -q
# 74 passed: شامل اضافه/ادمینشدن ربات، لینک مالک/غیرمالک، first-wins،
# self/blocked/loop referral، initData منقضی/idempotency webhook، تخصیص کانفیگ و SSE.
```
