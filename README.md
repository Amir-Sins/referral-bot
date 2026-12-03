# داشبورد دعوت — ربات معرف تلگرام + Mini App

ربات تلگرامی برای **عضوگیری** و **تحویل کانفیگ VPN** با یک وب‌اپ حرفه‌ای که همان داده‌ها را نشان می‌دهد: لینک دعوت اختصاصی، آمار، جدول برترین‌ها، دریافت کانفیگ و پنل مدیریت.

> ورود فقط از داخل تلگرام ممکن است. هیچ حالت نمایش/دمو، حساب نمونه یا ورود با رمز وجود ندارد.

## امکانات

- **ربات:** `/start` با لینک اختصاصی، بررسی عضویت چنل، تایید خودکار درخواست عضویت چنل خصوصی، `/stats`، `/top`، `/app` و منوی چت.
- **Mini App:** ورود خودکار با `initData` امضاشده تلگرام (HMAC-SHA256)، لینک دعوت با کپی/اشتراک/QR، نوار پیشرفت، فهرست دعوت‌ها، لیدربورد، تم روشن/تاریک.
- **تحویل کانفیگ VPN:** امتیاز از دعوت‌های تاییدشده، تحویل اتمیک از استخر (هیچ لینکی دو بار واگذار نمی‌شود)، اولین کانفیگ رایگان، سقف روزانه، صف انتظار شارژ و بلاک کاربر.
- **پنل ادمین:** KPI، نمودار ۱۴ روزه، تایید دستی دعوت‌ها، جستجوی کاربران، تنظیم چنل/آستانه/قیمت و تب «کانفیگ‌ها» برای ورود گروهی، غیرفعال‌سازی، حذف و تحویل دستی.

## راه‌اندازی

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # مقادیر را پر کنید
python run.py               # وب‌اپ + ربات با هم
```

بازکردن آدرس وب بیرون از تلگرام فقط صفحه «ورود با تلگرام» را نشان می‌دهد؛ این رفتار عمدی است.

### متغیرهای `.env`

| متغیر | توضیح |
| --- | --- |
| `BOT_TOKEN` | توکن ربات از @BotFather (الزامی) |
| `CHANNEL_ID` | `@channel` یا `-100…` (الزامی برای تایید عضویت) |
| `CHANNEL_INVITE_LINK` | لینک دعوت چنل خصوصی |
| `ADMIN_IDS` | شناسه‌های عددی ادمین، جدا با ویرگول |
| `WEBAPP_URL` | آدرس عمومی **https** وب‌اپ (الزامی برای Mini App) |
| `WEB_HOST` / `WEB_PORT` | پیش‌فرض `0.0.0.0:3000` |
| `REWARD_THRESHOLD` | تعداد دعوت لازم برای نوار جایزه |
| `CONFIG_POINTS_COST` | امتیاز هر کانفیگ (پیش‌فرض ۳) |
| `CONFIGS_PER_DAY` | سقف دریافت روزانه هر کاربر (پیش‌فرض ۱) |
| `CONFIG_TRIAL` | `1` = اولین کانفیگ رایگان |
| `INIT_DATA_MAX_AGE` | حداکثر عمر `initData` به ثانیه (پیش‌فرض ۲۴ ساعت) |
| `TRUSTED_HOSTS` | دامنه‌های مجاز، جدا با ویرگول (خالی = بدون بررسی) |
| `API_DOCS` | `1` = فعال‌شدن `/api/docs` (پیش‌فرض خاموش) |
| `RUN_BOT` | `0` = فقط وب‌اپ |

## انتشار (production)

1. سرور لینوکس + دامنه؛ پروژه را در `/opt/referral-app` قرار دهید.
2. سرویس systemd بسازید تا `python run.py` همیشه بالا بماند.
3. Nginx در جلوی اپ با TLS (Let's Encrypt) و پروکسی به `127.0.0.1:3000`؛ هدرهای `X-Forwarded-Proto` را پاس دهید.
4. در `.env` مقدار `WEBAPP_URL=https://your-domain.com` و `TRUSTED_HOSTS=your-domain.com` را بگذارید.
5. ربات را ادمین چنل کنید؛ در شروع، دکمه منو به Mini App وصل می‌شود.
6. از `data/app.db` نسخه پشتیبان روزانه بگیرید و دسترسی فایل را `600` کنید.

در شروع اجرا، تنظیمات ناقص (توکن، https، ادمین، چنل) به‌صورت هشدار در لاگ گزارش می‌شوند.

## امنیت

- احراز هویت فقط با `initData` تلگرام: بررسی HMAC، رد `auth_date` منقضی (پیش‌فرض ۲۴ ساعت) و رد امضای نامعتبر؛ بدون کوکی نشست و بدون CSRF.
- هدرهای امنیتی: CSP با `frame-ancestors` مخصوص تلگرام، `nosniff`، `no-referrer`، `Permissions-Policy`، HSTS روی https.
- محدودیت نرخ روی دریافت کانفیگ، صف شارژ و ورود انبوه؛ سقف روزانه و بلاک کاربر در لایه داده.
- تمام کوئری‌ها پارامتری، ورودی‌ها با Pydantic اعتبارسنجی می‌شوند؛ مستندات API پیش‌فرض خاموش است.

## ساختار

```
run.py                 اجرای هم‌زمان وب و ربات
app/config.py          تنظیمات از محیط + بررسی انتشار
app/database.py        SQLite: کاربران، دعوت‌ها، کانفیگ‌ها، تنظیمات
app/settings.py        تنظیمات زمان‌اجرا (DB مقدم بر محیط)
app/handlers.py        هندلرهای تلگرام
app/bot.py             ساخت اپلیکیشن و polling
app/web/auth.py        اعتبارسنجی initData
app/web/api.py         روت‌های JSON
app/web/server.py      اپ FastAPI + هدرهای امنیتی
app/web/ratelimit.py   محدودیت نرخ درون‌حافظه‌ای
app/web/static/        SPA فارسی RTL (بدون build)
tests/                 pytest
```

## استقرار (Vercel + pella)

راهنمای کامل قدمبهقدم در [DEPLOY.md](DEPLOY.md) است. خلاصه: وباپ (FastAPI) روی Vercel، ربات (polling) روی pella.app و دیتابیس مشترک PostgreSQL.

## تست

```bash
python -m pytest -q
```

- سلامت: `/api/health`
- نشست: `/api/session`
- احراز هویت: هدر `X-Telegram-Init-Data`

## عیب‌یابی

- **`Chat not found` هنگام بررسی عضویت:** ربات را ادمین چنل کنید و `CHANNEL_ID` را درست بگذارید.
- **دکمه WebApp نمایش داده نمی‌شود:** `WEBAPP_URL` باید با `https://` شروع شود.
- **صفحه «ورود با تلگرام» بیرون از تلگرام:** طبیعی است؛ اپ فقط داخل Mini App ورود می‌دهد.
- **ربات بالا نمی‌آید ولی وب کار می‌کند:** `BOT_TOKEN` خالی است یا `RUN_BOT=0`.

> نسخه پشتیبانی‌شده برای اجرای محلی: Python 3.12 و بالاتر. psycopg[binary] با Python 3.12/3.13 سازگار است.
>
> ویندوز:
> ```powershell
> py -3.12 -m venv .venv
> .\.venv\Scripts\Activate.ps1
> python -m pip install -r requirements.txt
> python run.py
> ```


---

## بهروزرسانی: PostgreSQL + دروازه عضویت چنلها

### متغیرهای جدید `.env`

| متغیر | توضیح |
| --- | --- |
| `DATABASE_URL` | آدرس PostgreSQL مشترک ربات و وباپ (`postgresql://user:pass@host:5432/db`). با تنظیم آن، تمام جدولها در Postgres ساخته میشوند و هر دو فرآیند همان دیتابیس را میخوانند. |
| `CHANNELS_JSON` | لیست چنلهایی که کاربر باید عضو شود، مثلاً `[{"chat_id":"@a","name":"چنل اصلی","invite_link":"https://t.me/a"},{"chat_id":"-100123","name":"چنل دوم","invite_link":"https://t.me/+abc"}]`. چنلها را میتوان از پنل وب (تب مدیریت → چنلها) هم ویرایش کرد؛ مقدار ذخیرهشده در دیتابیس مقدم بر ENV است. |
| `SOURCE_DB_PATH` / `SOURCE_TURSO_DATABASE_URL` | فقط برای اسکریپت مهاجرت؛ محل دیتابیس قدیمی. |

اگر `DATABASE_URL` خالی باشد، ربات مثل قبل از SQLite محلی استفاده میکند (برای توسعه و تست).

### جریان جدید `/start`

1. کاربر `/start` (یا لینک دعوت) میزند: فقط یک پیام با دکمهٔ شیشهای هر چنل و **دکمهٔ سبز «تایید عضویت»** در پایین میگیرد؛ دستوری غیر از `/help` و دستورات ادمین کار نمیکند.
2. کاربر دکمهٔ تایید را میزند: عضویت در **تک تک** چنلها با Bot API بررسی میشود.
   - اگر عضو نشده باشد: متن دکمه به «❌ عضو همه چنلها نشدهاید» و رنگ آن قرمز میشود، ۳ ثانیه میماند و سپس به حالت سبز برمیگردد.
   - اگر عضو شده باشد: تمام پیامهای قبلی ربات حذف، پیام خوشآمد با سه دکمهٔ شیشهای (**افزودن به گروه یا چنل**، **باز کردن وب اپ**، **راهنما**) فرستاده میشود.
3. رفرال فقط در همین لحظه و فقط برای **اولین** ثبتنام کاربر ثبت میشود. اگر کاربر قبلاً ثبتنام کرده باشد، لینک جدید اعتباری ندارد.
4. دعوتدهنده در چت خصوصی پیام میگیرد:

   ```
   +1 امتیاز
   کاربر {اسم کاربر} با موفقیت با لینک شما عضو شد
   ```

### جدولها

- `users`: `user_id` (عددی)، `username`، `first_name`، `referrer_id` (عددی)، `referrer_username`، `pending_referrer_id`، `verified_at`.
- `referrals`, `settings`, `vpn_configs`, `config_requests` (همانند قبل).
- `channels`: چنلهای قابل ویرایش توسط ادمین.
- `bot_messages`: پیامهای دروازه برای حذف بعد از تایید.

### مهاجرت از دیتابیس فعلی

```bash
pip install "psycopg[binary]" python-dotenv
DATABASE_URL="postgresql://..." python migrate_to_postgres.py
# یا برای کپی از دیتابیس قدیمی Turso (موقتاً `pip install libsql`):
DATABASE_URL="..." SOURCE_TURSO_DATABASE_URL="libsql://..." SOURCE_TURSO_AUTH_TOKEN="..." python migrate_to_postgres.py
```

ربات (`bot_run.py`) و وباپ (`server.py`) هر دو `DATABASE_URL` را از محیط میخوانند؛ نیازی به کد جداگانه برای ارتباط آنها نیست. وباپ از همان تابع `app/membership.py` برای بررسی عضویت و ثبت رفرال استفاده میکند (`/api/membership`, `/api/membership/confirm`).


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
