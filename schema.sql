-- کسب‌وکارهای مشتری
CREATE TABLE businesses (
 id SERIAL PRIMARY KEY,
 name TEXT NOT NULL,
 type TEXT,
 timezone TEXT NOT NULL DEFAULT 'Asia/Tehran',
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- اشتراک هر کسب‌وکار
CREATE TABLE subscriptions (
 id SERIAL PRIMARY KEY,
 business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
 plan TEXT NOT NULL CHECK (plan IN ('entry', 'pro', 'enterprise')),
 status TEXT NOT NULL DEFAULT 'trial'
 CHECK (status IN ('trial', 'active', 'expired', 'cancelled')),
 starts_at TIMESTAMPTZ NOT NULL,
 ends_at TIMESTAMPTZ NOT NULL,
 CHECK (ends_at > starts_at)
);
CREATE INDEX idx_subscriptions_business_ends
 ON subscriptions (business_id, ends_at DESC);
-- مدیران هر کسب‌وکار
CREATE TABLE admins (
 id SERIAL PRIMARY KEY,
 business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
 telegram_id BIGINT NOT NULL,
 UNIQUE (business_id, telegram_id)
);
-- خدمات هر کسب‌وکار
CREATE TABLE services (
 id SERIAL PRIMARY KEY,
 business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
 name TEXT NOT NULL,
 duration_min INTEGER NOT NULL CHECK (duration_min > 0),
 price INTEGER,
 is_active BOOLEAN NOT NULL DEFAULT TRUE
);
-- نوبت‌ها
CREATE TABLE appointments (
 id SERIAL PRIMARY KEY,
 business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
 service_id INTEGER NOT NULL REFERENCES services(id),
 customer_name TEXT NOT NULL,
 customer_phone TEXT NOT NULL,
 customer_telegram_id BIGINT,
 start_at TIMESTAMPTZ NOT NULL,
 end_at TIMESTAMPTZ NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending'
 CHECK (status IN ('pending', 'confirmed', 'cancelled')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK (end_at > start_at)
);
CREATE INDEX idx_appointments_business_time
 ON appointments (business_id, start_at);
