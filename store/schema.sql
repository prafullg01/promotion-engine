-- Schema for promotion engine

CREATE TABLE IF NOT EXISTS rule_sets (
    version INTEGER PRIMARY KEY,
    status VARCHAR(20) NOT NULL CHECK (status IN ('draft', 'published')),
    rules JSONB NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    published_at TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_rule_sets_status ON rule_sets(status);

-- Trigger to prevent modification of published rule sets
CREATE OR REPLACE FUNCTION prevent_published_modification()
RETURNS TRIGGER AS $$
BEGIN
    IF OLD.status = 'published' AND NEW.status != OLD.status THEN
        RAISE EXCEPTION 'Cannot modify published rule set';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_prevent_published_mod ON rule_sets;
CREATE TRIGGER trg_prevent_published_mod
BEFORE UPDATE ON rule_sets
FOR EACH ROW EXECUTE FUNCTION prevent_published_modification();

-- Active ruleset pointer (single row table)
CREATE TABLE IF NOT EXISTS active_ruleset (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    version INTEGER NOT NULL REFERENCES rule_sets(version)
);

-- Quotes
CREATE TABLE IF NOT EXISTS quotes (
    id SERIAL PRIMARY KEY,
    ruleset_version INTEGER NOT NULL,
    engine_version VARCHAR(20) NOT NULL,
    input JSONB NOT NULL,
    result JSONB NOT NULL,
    result_hash VARCHAR(32) NOT NULL,
    total_minor INTEGER NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_quotes_created ON quotes(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_quotes_ruleset ON quotes(ruleset_version);

-- Orders
CREATE TABLE IF NOT EXISTS orders (
    id SERIAL PRIMARY KEY,
    quote_id INTEGER UNIQUE REFERENCES quotes(id),
    customer_id VARCHAR(100),
    status VARCHAR(20) NOT NULL CHECK (status IN ('pending', 'confirmed', 'cancelled')),
    total_minor INTEGER NOT NULL,
    confirmed_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);

-- Offer claims (for once-per-30-days limits)
CREATE TABLE IF NOT EXISTS offer_claims (
    customer_id VARCHAR(100) NOT NULL,
    claim_key VARCHAR(200) NOT NULL,
    order_id INTEGER REFERENCES orders(id),
    state VARCHAR(20) NOT NULL CHECK (state IN ('PENDING', 'CONFIRMED', 'RELEASED')),
    claimed_at TIMESTAMP NOT NULL DEFAULT NOW(),
    blocked_until TIMESTAMP NOT NULL,
    PRIMARY KEY (customer_id, claim_key)
);

CREATE INDEX IF NOT EXISTS idx_offer_claims_blocked ON offer_claims(blocked_until);

-- Offer claim events (audit log)
CREATE TABLE IF NOT EXISTS offer_claim_events (
    id SERIAL PRIMARY KEY,
    customer_id VARCHAR(100) NOT NULL,
    claim_key VARCHAR(200) NOT NULL,
    order_id INTEGER,
    event_type VARCHAR(20) NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_claim_events_customer ON offer_claim_events(customer_id, claim_key);

-- Return units
CREATE TABLE IF NOT EXISTS return_units (
    order_id INTEGER NOT NULL REFERENCES orders(id),
    line_id VARCHAR(100) NOT NULL,
    unit_index INTEGER NOT NULL,
    refund_minor INTEGER NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    PRIMARY KEY (order_id, line_id, unit_index)
);

-- Seed default ruleset v1
INSERT INTO rule_sets (version, status, rules, content_hash, published_at)
VALUES (
    1,
    'published',
    '[]'::jsonb,
    'default',
    NOW()
) ON CONFLICT (version) DO NOTHING;

INSERT INTO active_ruleset (id, version)
VALUES (1, 1)
ON CONFLICT (id) DO NOTHING;
