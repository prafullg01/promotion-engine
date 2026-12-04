# How to Start and Test the Project

## Step 1: Start Docker Desktop

1. Open **Docker Desktop** application
2. Wait for it to fully start (you'll see "Docker Desktop is running" in system tray)
3. Verify it's running by opening PowerShell and running: `docker ps`

## Step 2: Start the Promotion Engine

Open PowerShell in the project directory and run:

```powershell
cd C:\Users\Prafull\Desktop\aptos\promotion-engine

# Build and start all services
docker compose up --build
```

**Wait for these messages:**
- `postgres | database system is ready to accept connections`
- `api1 | Application startup complete`
- `api2 | Application startup complete`
- `nginx | start worker processes`

This will take 2-3 minutes the first time (building images).

## Step 3: Verify Services are Running

Open a **NEW PowerShell window** (keep the first one running) and test:

```powershell
# Test health endpoint
curl http://localhost:8080/health

# Should return: {"status":"ok","replica":"api1"} or api2
```

## Step 4: Run Full API Test

```powershell
# In the new PowerShell window
cd C:\Users\Prafull\Desktop\aptos\promotion-engine
python test_api.py
```

This will:
- Create a promotion rule
- Publish it
- Create a quote
- Test replay
- Create an order
- Verify everything works!

## Step 5: Access the API

Once running, you can access:

- **Load Balancer**: http://localhost:8080
- **Replica 1**: http://localhost:8001
- **Replica 2**: http://localhost:8002
- **Health Check**: http://localhost:8080/health

## Stop the Services

In the PowerShell where docker compose is running:
- Press `Ctrl+C`
- Or run: `docker compose down`

## Quick Test (Without Docker)

If you just want to verify the code works:

```powershell
python demo.py
python test_system.py
python run_all_tests.py
```

All these work WITHOUT Docker!

## Troubleshooting

**Docker not starting?**
- Make sure Docker Desktop is running
- Check Docker Desktop settings → Resources → WSL Integration

**Port already in use?**
- Stop any other services using ports 8080, 8001, 8002, 5432
- Or change ports in docker-compose.yml

**Build fails?**
- Make sure you're in the project directory
- Try: `docker compose down` then `docker compose up --build` again

**API not responding?**
- Wait 30 seconds after "startup complete" messages
- Check logs: `docker compose logs api1`
