-- Promotion engine schema. Idempotent: every replica runs it at start-up under an
-- advisory lock, so two replicas starting together cannot race.

-- Rule sets are immutable once written. A version is a row; publishing flips a
-- single-row pointer in the same transaction, which is what makes it atomic.
CREATE SEQUENCE IF NOT EXISTS rule_set_version_seq;

CREATE TABLE IF NOT EXISTS rule_sets (
    version       INTEGER PRIMARY KEY,
    status        TEXT NOT NULL CHECK (status IN ('draft', 'published')),
    rules         JSONB NOT NULL,
    content_hash  TEXT NOT NULL,
    note          TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at  TIMESTAMPTZ
);

CREATE OR REPLACE FUNCTION rule_sets_immutable() RETURNS trigger AS $$
BEGIN
    IF NEW.rules IS DISTINCT FROM OLD.rules OR NEW.version <> OLD.version THEN
        RAISE EXCEPTION 'rule set % is immutable', OLD.version;
    END IF;
    IF OLD.status = 'published' AND NEW.status <> 'published' THEN
        RAISE EXCEPTION 'rule set % cannot be unpublished', OLD.version;
    END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_rule_sets_immutable ON rule_sets;
CREATE TRIGGER trg_rule_sets_immutable BEFORE UPDATE ON rule_sets
    FOR EACH ROW EXECUTE FUNCTION rule_sets_immutable();

CREATE TABLE IF NOT EXISTS active_rule_set (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    version      INTEGER NOT NULL REFERENCES rule_sets (version),
    switched_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- A quote stores everything the pure pricer needs (cart + full context, including
-- as_of and the claims it saw), so replay re-runs the same function on the same input.
CREATE TABLE IF NOT EXISTS quotes (
    id               BIGSERIAL PRIMARY KEY,
    ruleset_version  INTEGER NOT NULL REFERENCES rule_sets (version),
    engine_version   TEXT NOT NULL,
    customer_id      TEXT,
    request          JSON NOT NULL,   -- JSON, not JSONB: stored and returned whole, never
    result           JSON NOT NULL,   -- queried inside, so skip the binary conversion
    total_minor      BIGINT NOT NULL,
    discount_minor   BIGINT NOT NULL,
    result_hash      TEXT NOT NULL,
    supersedes       BIGINT REFERENCES quotes (id),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_quotes_created ON quotes (created_at);

-- origin_quote_id is the quote the client asked to redeem; quote_id is the one the
-- order was finally priced with (different if a claim race forced a re-price).
-- UNIQUE(origin_quote_id) makes POST /orders idempotent per quote.
CREATE TABLE IF NOT EXISTS orders (
    id               BIGSERIAL PRIMARY KEY,
    origin_quote_id  BIGINT NOT NULL UNIQUE REFERENCES quotes (id),
    quote_id         BIGINT NOT NULL REFERENCES quotes (id),
    customer_id      TEXT,
    status           TEXT NOT NULL CHECK (status IN ('PENDING', 'CONFIRMED', 'CANCELLED', 'EXPIRED')),
    total_minor      BIGINT NOT NULL,
    hold_expires_at  TIMESTAMPTZ NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    confirmed_at     TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_orders_customer_month ON orders (customer_id, confirmed_at) WHERE status = 'CONFIRMED';
CREATE INDEX IF NOT EXISTS idx_orders_pending ON orders (hold_expires_at) WHERE status = 'PENDING';

-- One row per (customer, limited rule). The row is the lock: claiming is a single
-- conditional upsert, so two replicas claiming in the same millisecond serialise on
-- the primary key and exactly one wins.
--   HELD       order placed, not yet paid; expires_at = hold expiry
--   CONFIRMED  order paid; expires_at = confirmed_at + once_per_days
--   RELEASED   order cancelled or expired
-- A row is free when RELEASED or expires_at <= now(): an abandoned order's hold
-- frees itself, no sweeper required.
CREATE TABLE IF NOT EXISTS offer_claims (
    customer_id  TEXT NOT NULL,
    rule_id      TEXT NOT NULL,
    order_id     BIGINT NOT NULL REFERENCES orders (id),
    state        TEXT NOT NULL CHECK (state IN ('HELD', 'CONFIRMED', 'RELEASED')),
    claimed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (customer_id, rule_id)
);

CREATE TABLE IF NOT EXISTS claim_events (
    id           BIGSERIAL PRIMARY KEY,
    customer_id  TEXT NOT NULL,
    rule_id      TEXT NOT NULL,
    order_id     BIGINT NOT NULL,
    event        TEXT NOT NULL,
    at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One row per returned unit: the primary key makes a double refund impossible.
CREATE TABLE IF NOT EXISTS returned_units (
    order_id      BIGINT NOT NULL REFERENCES orders (id),
    line_id       TEXT NOT NULL,
    unit_index    INTEGER NOT NULL,
    refund_minor  BIGINT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (order_id, line_id, unit_index)
);
