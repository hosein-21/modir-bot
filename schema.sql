-- Schema of the modir-bot Postgres database; mirrors init_db() in main.py.
-- Documentation only: the bot creates these tables itself at startup.

CREATE TABLE IF NOT EXISTS modir_chats (
    chat_id BIGINT PRIMARY KEY,
    data JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS modir_warns (
    chat_id BIGINT,
    user_id BIGINT,
    n INT NOT NULL DEFAULT 0,
    PRIMARY KEY (chat_id, user_id)
);

CREATE TABLE IF NOT EXISTS modir_tickets (
    owner_msg_id BIGINT PRIMARY KEY,
    user_id BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS nobtik_settings (
    chat_id BIGINT PRIMARY KEY,
    slug TEXT UNIQUE NOT NULL,
    sms_credit INT NOT NULL DEFAULT 50,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS nobtik_services (
    id SERIAL PRIMARY KEY,
    chat_id BIGINT NOT NULL,
    name TEXT NOT NULL,
    duration_min INT NOT NULL DEFAULT 30,
    price INT NOT NULL DEFAULT 0,
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS nobtik_appointments (
    id SERIAL PRIMARY KEY,
    chat_id BIGINT NOT NULL,
    service_id INT REFERENCES nobtik_services(id) ON DELETE CASCADE,
    customer_name TEXT NOT NULL,
    customer_phone TEXT NOT NULL,
    start_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    reminder_24h_sent BOOLEAN NOT NULL DEFAULT FALSE,
    reminder_2h_sent BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    customer_tg_id BIGINT
);
