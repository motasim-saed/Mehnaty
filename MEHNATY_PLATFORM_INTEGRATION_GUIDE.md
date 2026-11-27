# 📖 دليل التكامل الشامل لمنصة مهنتي (Mehnaty Platform Integration Guide)

هذا الدليل مخصص لك ولمطوري منصة مهنتي (الموقع/السيرفر)، ويشرح خطوة بخطوة جميع التعديلات المطلوبة في **قاعدة البيانات (Supabase)** و**السيرفر الخلفي (Backend / Django / Python)** و**الواجهة الأمامية للموقع (Frontend)** للربط مع تطبيق بوابة الرسائل القصيرة (Mehnaty SMS Gateway).

---

## 📑 الفهرس
1. [الإجابة عن كلمة المرور (PIN)](#1-كلمة-المرور-pin)
2. [المرحلة الأولى: إعداد قاعدة البيانات في Supabase](#2-المرحلة-الأولى-إعداد-قاعدة-البيانات-في-supabase)
3. [المرحلة الثانية: إعداد متغيرات البيئة في سيرفر الموقع (Backend .env)](#3-المرحلة-الثانية-إعداد-متغيرات-البيئة-في-سيرفر-الموقع-backend-env)
4. [المرحلة الثالثة: تعديلات السيرفر الخلفي (Backend / Django / Python)](#4-المرحلة-الثالثة-تعديلات-السيرفر-الخلفي-backend--django--python)
5. [المرحلة الرابعة: الواجهة الأمامية للموقع (Frontend / تجربة المستخدم)](#5-المرحلة-الرابعة-الواجهة-الأمامية-للموقع-frontend--تجربة-المستخدم)
6. [المرحلة الخامسة: تدفق دورة حياة طلب التحقق (Life Cycle Workflow)](#6-المرحلة-الخامسة-تدفق-دورة-حياة-طلب-التحقق-life-cycle-workflow)
7. [جدول استكشاف الأخطاء والحلول](#7-جدول-استكشاف-الأخطاء-والحلول)

---

## 1. كلمة المرور (PIN)
> **نعم بالتأكيد!** أنت من يحدد ويكتب كلمة المرور بنفسك:
> 1. **الرمز المبدئي:** تكتبه في ملف `.env` داخل سطر `DEFAULT_INITIAL_PIN=1234` (أو أي 4 أرقام تختارها بنفسك).
> 2. **عند أول فتح للتطبيق:** يطلب منك التطبيق هذا الرمز المبدئي، وفور إدخاله ينقلك التطبيق تلقائياً لشاشة **"تعيين رمز PIN جديد"** لتكتب وتؤكد كلمة المرور الخاصة بك التي لن يعرفها أحد غيرك.
> 3. **في أي وقت لاحق:** يمكنك الدخول إلى شاشة **"الإعدادات"** والضغط على **"تغيير كلمة المرور"** بعد التحقق ببصمة إصبعك أو بالرمز الحالي.

---

## 2. المرحلة الأولى: إعداد قاعدة البيانات في Supabase

افتح لوحة تحكم Supabase الخاصة بمشروعك، ثم ادخل على **SQL Editor** ونفّذ الأوامر التالية:

### أ) إنشاء جدول طلبات الرسائل (`sms_requests`):
```sql
create table if not exists sms_requests (
  id uuid primary key default gen_random_uuid(),
  phone text not null,                       -- رقم هاتف المستخدم المستلم (مثال: 770000000)
  code text not null,                        -- كود التحقق OTP المولد من الموقع (مثال: 4892)
  secret_token text not null,                -- توكن الحماية المشترك السري (GATEWAY_SECRET_TOKEN)
  status text default 'pending',             -- الحالة: pending, sent, verified, failed, superseded, unauthorized
  is_verified boolean default false,         -- هل تحقق المستخدم وسجل الدخول بنجاح؟
  created_at timestamptz default now(),      -- وقت طلب الكود من الموقع
  sent_at timestamptz,                       -- وقت خروج رسالة الـ SMS الفعلي من الشريحة
  verified_at timestamptz,                   -- وقت إدخال المستخدم للرمز بنجاح في الموقع
  sender_sim text,                           -- رقم الشريحة التي أرسلت الرمز
  error text                                 -- رسالة الخطأ في حال حدوث عائق (مثل: رصيد منتهي)
);

-- فهرس لتسريع استعلامات البحث برقم الهاتف والحالة
create index if not exists idx_sms_requests_phone on sms_requests(phone);
create index if not exists idx_sms_requests_status on sms_requests(status);
```

### ب) تفعيل البث المباشر اللحظي (Realtime):
```sql
-- تفعيل البث اللحظي للجدول ليصل الهاتف فوراً دون أي تأخير
alter publication supabase_realtime add table sms_requests;
```

### ج) إنشاء جدول حالة السيرفر والشريحة (`gateway_servers`):
```sql
create table if not exists gateway_servers (
  id text primary key,                       -- معرف البوابة: 'primary_sim'
  online boolean default false,              -- هل تطبيق الهاتف متصل بالإنترنت الآن؟
  sim_number text,                           -- رقم الشريحة المعتمد كدليل للمنصة
  is_verified boolean default false,         -- تم اعتماد رقم الشريحة
  is_active boolean default true,            -- هل البوابة مفعلة لاستقبال الإرسال؟
  today_sent int default 0,                  -- عدد الرسائل المرسلة اليوم
  last_seen timestamptz default now()        -- وقت آخر نبضة حياة من الهاتف (Heartbeat)
);

-- إدراج السجل الافتراضي
insert into gateway_servers (id, online, is_active)
values ('primary_sim', false, true)
on conflict (id) do nothing;
```

---

## 3. المرحلة الثانية: إعداد متغيرات البيئة في سيرفر الموقع (Backend .env)

في ملف `.env` الخاص بمشروع الموقع (Django / Node.js / Laravel):
ضع نفس التوكن بالضبط ونفس بيانات Supabase:

```ini
# بيانات Supabase لموقع مهنتي
SUPABASE_URL=https://your-project-id.supabase.co
SUPABASE_KEY=your-supabase-service-role-or-anon-key

# توكن الأمان المشترك (يجب أن يطابق تماماً GATEWAY_SECRET_TOKEN في تطبيق الجوال)
GATEWAY_SECRET_TOKEN=mehnaty_secure_secret_token_2026
```

> ⚠️ **أهمية أمنية قصوى:** في حال قام شخص خبيث بالحصول على مفتاح Supabase وحاول إدراج أرقام عشوائية لإفراغ رصيدك، سيقوم تطبيق الهاتف برفض أي طلب لا يحمل `secret_token` الصحيح ويضع حالته `unauthorized` فوراً!

---

## 4. المرحلة الثالثة: تعديلات السيرفر الخلفي (Backend / Django / Python)

### 1) عند طلب المستخدم كود تحقق جديد (إرسال / إعادة إرسال):

عندما يطلب المستخدم تسجيل الدخول برقم هاتفه، قم بإنشاء الكود وإدراجه في جدول `sms_requests`:

```python
import os
import random
from datetime import datetime, timezone
from supabase import create_client

supabase = create_client(
    os.getenv("SUPABASE_URL"),
    os.getenv("SUPABASE_KEY")
)
GATEWAY_SECRET = os.getenv("GATEWAY_SECRET_TOKEN")

def send_verification_otp(phone_number: str) -> dict:
    # 1. توليد كود التحقق (4 أو 6 أرقام)
    otp_code = str(random.randint(1000, 9999))
    
    # 2. تنظيف وتوحيد صيغة رقم الهاتف
    clean_phone = phone_number.strip().replace(" ", "").replace("-", "")
    
    # 3. إدراج الطلب في Supabase (سيستقبله تطبيق الجوال فوراً عبر البث اللحظي)
    data = {
        "phone": clean_phone,
        "code": otp_code,
        "secret_token": GATEWAY_SECRET,  # ضروري جداً للأمان
        "status": "pending",
        "is_verified": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    
    response = supabase.table("sms_requests").insert(data).execute()
    
    # حفظ الكود في الجلسة أو الكاش لمطابقته لاحقاً
    return {
        "success": True,
        "request_id": response.data[0]["id"] if response.data else None,
        "phone": clean_phone
    }
```

### 2) عند قيام المستخدم بإدخال الكود بنجاح في الموقع (التحقق):

عندما يدخل المستخدم الكود الصحيح ويتم تسجيل دخوله، حدّث السجل ليعكس ذلك في شاشة السجل والتقارير داخل تطبيق الهاتف:

```python
def verify_user_otp(phone_number: str, entered_code: str) -> bool:
    clean_phone = phone_number.strip()
    
    # تحقق من صحة الكود في السيرفر (من الجلسة أو قاعدة البيانات)
    # ... كود التحقق الخاص بك ...
    is_valid = (entered_code == expected_code)
    
    if is_valid:
        # تحديث السجل في Supabase ليظهر في هاتف البوابة: "تم التحقق والدخول للمنصة ✅"
        supabase.table("sms_requests") \
            .update({
                "is_verified": True,
                "verified_at": datetime.now(timezone.utc).isoformat(),
                "status": "verified"
            }) \
            .eq("phone", clean_phone) \
            .eq("code", entered_code) \
            .execute()
            
        return True
    
    return False
```

### 3) فحص حالة سيرفر الرسائل من الموقع (اختياري لكن ممتاز للمستخدمين):

يمكنك التأكد في الموقع قبل إرسال الرسالة من أن جوال البوابة متصل بالإنترنت وشغال:

```python
def is_sms_gateway_online() -> bool:
    response = supabase.table("gateway_servers").select("*").eq("id", "primary_sim").execute()
    if response.data:
        server = response.data[0]
        # فحص هل البوابة مفعلة ومتصلة
        return server.get("online", False) and server.get("is_active", False)
    return False
```

---

## 5. المرحلة الرابعة: الواجهة الأمامية للموقع (Frontend / تجربة المستخدم)

1. **عرض رقم الشريحة للمستخدمين كدليل وموثوقية:**
   - يمكنك جلب رقم الشريحة من جدول `gateway_servers.sim_number`.
   - إظهار رسالة للمستخدم في صفحة التحقق:  
     *«ستصلك رسالة SMS تحمل رمز التحقق من الرقم المعتمد للمنصة: `77xxxxxxx`»*.
   - هذا يمنع المستخدم من الشك في مصدر الرسالة ويزيد من مصداقية المنصة.

2. **زر إعادة إرسال الكود (Resend Code):**
   - اضبط عداد تنازلي (مثلاً 60 ثانية) قبل السماح للمستخدم بالضغط على "إعادة إرسال".
   - إذا ضغط المستخدم إعادة إرسال، سيقوم تطبيق الهاتف تلقائياً بإلغاء الكود القديم وإرسال الكود الجديد فقط لمنع تكرار الرسائل وتوفير الرصيد.

---

## 6. المرحلة الخامسة: تدفق دورة حياة طلب التحقق (Life Cycle Workflow)

```mermaid
sequenceDiagram
    autonumber
    actor User as المستخدم في الموقع
    participant Web as منصة مهنتي (Backend)
    participant DB as سوبابيس (Supabase Realtime)
    participant App as تطبيق البوابة (Mehnaty Gateway)
    participant Tel as شريحة الهاتف (SIM Card)

    User->>Web: إدخال رقم الهاتف لطلب كود الدخول
    Web->>DB: إدراج سجل جديد (phone, code, secret_token, status='pending')
    DB-->>App: بث لحظي فوري (Realtime Stream)
    App->>App: التحقق من صحة secret_token
    alt توكن غير صحيح أو مفقود
        App->>DB: تحديث status='unauthorized' (حجب الطلب فوراً)
    else توكن سليم
        App->>Tel: إرسال الرسالة عبر SmsManager
        alt نجاح الإرسال من الشريحة
            App->>DB: تحديث status='sent' + sent_at=now()
            Tel-->>User: وصول رسالة الـ SMS إلى هاتف المستخدم
            User->>Web: إدخال كود التحقق في الموقع
            Web->>DB: تحديث is_verified=true + verified_at=now()
            DB-->>App: تحديث شاشة السجل: "تم التحقق والدخول للمنصة ✅"
        else فشل الإرسال (رصيد غير كافٍ / لا توجد شبكة)
            App->>DB: تحديث status='failed' + error='رصيد الشريحة منتهي'
            App->>App: إظهار تنبيه الخلل في شاشة السجل بالتطبيق
        end
    end
```

---

## 7. جدول استكشاف الأخطاء والحلول

| المشكلة | السبب المتوقع | الحل |
| :--- | :--- | :--- |
| الطلب يظهر في التطبيق بحالة **محجوب (بدون توكن)** | السيرفر يرسل طلب بدون `secret_token` أو التوكن غير مطابق | تأكد من مطابقة `GATEWAY_SECRET_TOKEN` في ملف `.env` للموقع مع ملف `.env` لتطبيق الجوال |
| لا تصل الرسائل للهاتف إطلاقاً وتظل **pending** | البث المباشر غير مفعل لجدول `sms_requests` | نفّذ في سوبابيس: `alter publication supabase_realtime add table sms_requests;` |
| تظهر حالة **فشل الإرسال من الشريحة** | رصيد الشريحة نفد أو لا توجد تغطية شبكة | قم بشحن رصيد رسائل SMS للشريحة أو تأكد من إشارة الشبكة في الهاتف |
| ظهور كود قديم وكود جديد | المستخدم طلب إعادة إرسال | التطبيق مبرمج تلقائياً لإلغاء القديم (`superseded`) وإرسال الأخير فقط |
| ظهور "صلاحية إرسال الرسائل غير مفعلة" | لم يتم منح صلاحية `SEND_SMS` | اضغط على زر "تفعيل" في الشاشة الرئيسية للتطبيق ووافق على الصلاحية |

---

✅ **هذا الدليل تم حفظه لك في المشروع باسم:**  
[`MEHNATY_PLATFORM_INTEGRATION_GUIDE.md`](file:///c:/Users/USER/AndroidStudioProjects/mehnaty_notifaction/MEHNATY_PLATFORM_INTEGRATION_GUIDE.md)  
يمكنك الرجوع إليه أو إرساله للمطور في أي وقت!

