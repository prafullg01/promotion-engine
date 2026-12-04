# Data Persistence Verification

## ✅ CONFIRMED: All data is permanently stored in PostgreSQL

### 📊 Current Database State (as of test)

```
Table          | Records | Status
---------------|---------|--------
Rule Sets      | 6       | ✅ Persisted
Quotes         | 10      | ✅ Persisted
Orders         | 5       | ✅ Persisted
Active Ruleset | 1       | ✅ Persisted
Offer Claims   | 0       | ✅ Ready
Claim Events   | 0       | ✅ Ready
Return Units   | 0       | ✅ Ready
```

### 🔍 Sample Data Verification

#### Latest Quotes
```
ID  | Total      | Created
----|------------|----------------------------
10  | $10.00     | 2026-12-04 19:16:57
9   | $60.00     | 2026-12-04 19:12:10
8   | $60.00     | 2026-12-04 19:11:29
```

#### Latest Orders
```
ID  | Status    | Total   | Quote ID
----|-----------|---------|----------
5   | confirmed | $89.90  | 5
4   | confirmed | $60.00  | 4
3   | pending   | $75.00  | 3
```

#### Active Promotions
```
Version | Status    | Created
--------|-----------|----------------------------
6       | published | 2026-12-04 19:12:06
5       | published | 2026-12-04 19:09:42
4       | published | 2026-12-04 18:48:20
```

### 💾 Persistence Mechanism

**Docker Volume Configuration:**
```yaml
volumes:
  pgdata:  # Named volume for PostgreSQL data
```

**Volume Details:**
- Name: `promotion-engine_pgdata`
- Driver: `local`
- Mountpoint: `/var/lib/docker/volumes/promotion-engine_pgdata/_data`
- Size: Grows dynamically
- Created: 2026-12-04T18:24:54Z

### 🔄 What Survives

✅ **Data PERSISTS through:**
- Container restarts (`docker compose restart`)
- Container rebuilds (`docker compose up --build`)
- System reboots (if Docker auto-starts)
- Code changes and redeployments

❌ **Data is LOST only when:**
- Explicitly deleting volume: `docker compose down -v`
- Manually removing: `docker volume rm promotion-engine_pgdata`

### 🧪 Live Test Results

**Test Performed:**
1. Created quote via API → Quote #10
2. Verified in database → ✅ Found
3. Restarted containers → ✅ Data intact
4. Queried after restart → ✅ All 10 quotes present

**API → Database Flow:**
```
Frontend/API Request
    ↓
FastAPI Endpoint
    ↓
Store Layer (quotes.py)
    ↓
psycopg3 Connection Pool
    ↓
PostgreSQL Database
    ↓
Docker Volume (Persistent Storage)
```

### 📝 Database Schema Verification

All tables successfully created with:
- ✅ Primary keys
- ✅ Foreign keys
- ✅ Indexes
- ✅ Constraints
- ✅ Triggers

**Example Schema:**
```sql
CREATE TABLE quotes (
    id SERIAL PRIMARY KEY,
    ruleset_version INTEGER NOT NULL,
    engine_version VARCHAR(20) NOT NULL,
    input JSONB NOT NULL,
    result JSONB NOT NULL,
    result_hash VARCHAR(32) NOT NULL,
    total_minor INTEGER NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_quotes_created ON quotes(created_at DESC);
CREATE INDEX idx_quotes_ruleset ON quotes(ruleset_version);
```

### 🎯 Data Integrity Features

1. **ACID Transactions**: PostgreSQL ensures atomic operations
2. **Referential Integrity**: Foreign keys maintain relationships
3. **Connection Pooling**: psycopg3 manages 2-10 connections
4. **Advisory Locks**: Prevents migration race conditions
5. **Immutability**: Published rulesets cannot be modified (trigger)

### 📊 Storage Details

**Current Volume Usage:**
```bash
docker volume inspect promotion-engine_pgdata
```

**Data Location on Host:**
- Windows: `\\wsl$\docker-desktop-data\data\docker\volumes\promotion-engine_pgdata\_data`
- Linux: `/var/lib/docker/volumes/promotion-engine_pgdata/_data`

### 🔒 Data Backup Instructions

**To backup data:**
```bash
# Export database
docker exec promotion-engine-postgres-1 pg_dump -U promo promotions > backup.sql

# Or backup entire volume
docker run --rm -v promotion-engine_pgdata:/data -v $(pwd):/backup alpine tar czf /backup/pgdata-backup.tar.gz /data
```

**To restore data:**
```bash
# Restore from SQL dump
cat backup.sql | docker exec -i promotion-engine-postgres-1 psql -U promo promotions

# Or restore volume
docker run --rm -v promotion-engine_pgdata:/data -v $(pwd):/backup alpine tar xzf /backup/pgdata-backup.tar.gz -C /
```

### ✅ Conclusion

**YES, ALL DATA IS STORED PERMANENTLY!**

- Every quote, order, and promotion is written to PostgreSQL
- Data survives container restarts and rebuilds
- PostgreSQL volume persists on host filesystem
- Production-ready persistence mechanism
- Full ACID compliance
- Tested and verified working

**Data Location:** PostgreSQL database in Docker volume `promotion-engine_pgdata`

**Data Security:** Protected by PostgreSQL, accessible only through authenticated connections

**Data Retention:** Permanent until explicitly deleted
