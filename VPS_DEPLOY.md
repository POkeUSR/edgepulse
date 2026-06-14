# Bybit Scanner VPS Deploy

Target VPS minimum for 100 symbols:

- 2 CPU cores
- 4 GB RAM
- 40 GB NVMe
- Ubuntu 24.04
- 2-4 GB swap

## Migration Summary

When moving the existing Windows project to Ubuntu, preserve:

```text
project source code
.env
data/events.db
```

`data/events.db` is mandatory. It contains the long-term history for:

```text
Statistical Events
Liquidation AI Statistical Agent
```

Redis transfer is optional. Redis contains live/runtime state and short rolling
history. If Redis is not transferred, the app will rebuild live Redis state after
startup.

Do not transfer:

```text
.venv/
__pycache__/
.ruff_cache/
screenshots/
*.log
*.zip
*.tar.gz
```

## 0. Stop Windows Runtime Before Copying

On Windows, stop the current `main.py` process before copying `data/events.db`.

Find process:

```powershell
Get-CimInstance Win32_Process -Filter "name = 'python.exe'" |
  Where-Object { $_.CommandLine -match 'C:\\dev\\bybit.*main\.py' } |
  Select-Object ProcessId,CommandLine
```

Stop process:

```powershell
Stop-Process -Id PROCESS_ID -Force
```

Verify the SQLite database exists:

```powershell
Get-Item C:\dev\bybit\data\events.db
```

Recommended transfer archive from Windows:

```powershell
Compress-Archive -Path C:\dev\bybit\* -DestinationPath C:\dev\bybit-transfer.zip -Force
```

Before uploading, remove large/runtime files from the archive if needed. The
required runtime file is:

```text
data/events.db
```

Alternative with `scp`:

```powershell
scp -r C:\dev\bybit user@SERVER_IP:/tmp/bybit
```

## 1. Install system packages

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip redis-server git curl ufw rsync sqlite3
```

## 2. Enable Redis

```bash
sudo systemctl enable redis-server
sudo systemctl start redis-server
redis-cli ping
```

Expected:

```text
PONG
```

## 3. Create app user and directory

```bash
sudo useradd --system --create-home --shell /usr/sbin/nologin bybit
sudo mkdir -p /opt/bybit
sudo chown -R bybit:bybit /opt/bybit
```

Copy project files into:

```text
/opt/bybit
```

Do not copy runtime files:

```text
__pycache__/
.ruff_cache/
screenshots/
*.log
app_run.out.log
app_run.err.log
```

If files were uploaded to `/tmp/bybit`, move them into place:

```bash
sudo rsync -a --exclude '.venv' --exclude '__pycache__' --exclude '*.log' /tmp/bybit/ /opt/bybit/
sudo chown -R bybit:bybit /opt/bybit
```

Required after migration:

```bash
test -f /opt/bybit/data/events.db && echo "events.db OK"
sudo chown bybit:bybit /opt/bybit/data/events.db
```

## 4. Create virtual environment

```bash
cd /opt/bybit
sudo -u bybit python3 -m venv .venv
sudo -u bybit .venv/bin/pip install --upgrade pip
sudo -u bybit .venv/bin/pip install -r requirements.txt
```

## 5. Configure environment

```bash
sudo cp /opt/bybit/.env.example /opt/bybit/.env
sudo nano /opt/bybit/.env
sudo chown bybit:bybit /opt/bybit/.env
sudo chmod 600 /opt/bybit/.env
```

Fill real values:

```env
BYBIT_API_KEY=
BYBIT_API_SECRET=
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
OPENAI_API_KEY=
CMC_API_KEY=
```

If migrating from Windows, prefer copying the existing `.env` and then checking
server-specific values:

```bash
sudo chown bybit:bybit /opt/bybit/.env
sudo chmod 600 /opt/bybit/.env
grep -E "REDIS_HOST|REDIS_PORT|LIQUIDATION_MIN_TOTAL_USD|CMC_API_KEY" /opt/bybit/.env
```

Expected Redis values on the VPS:

```env
REDIS_HOST=localhost
REDIS_PORT=6379
```

Liquidation AI settings:

```env
LIQUIDATION_MIN_TOTAL_USD=10000
LIQUIDATION_DECISION_WINDOW_MINUTES=60
LIQUIDATION_AI_CONTINUATION_THRESHOLD=65
LIQUIDATION_AI_MEAN_REVERSION_THRESHOLD=65
LIQUIDATION_AI_TELEGRAM_ENABLED=false
LIQUIDATION_AI_MIN_CONFIDENCE=HIGH
LIQUIDATION_AI_MIN_SAMPLE_SIZE=50
CMC_CONTEXT_ENABLED=true
CMC_CONTEXT_TTL_SECONDS=300
```

`CMC_API_KEY` is optional. Without it, the app still stores liquidation events,
but CoinMarketCap fields stay empty/unknown.

## 5.1 Optional Redis Transfer

Redis transfer is not required for long-term analytics. Skip this section unless
you specifically need to preserve live runtime history and streams.

On the old machine:

```powershell
redis-cli SAVE
```

Find and copy `dump.rdb` from the old Redis data directory.

On Ubuntu:

```bash
sudo systemctl stop redis-server
sudo cp dump.rdb /var/lib/redis/dump.rdb
sudo chown redis:redis /var/lib/redis/dump.rdb
sudo systemctl start redis-server
redis-cli ping
```

Expected:

```text
PONG
```

If Redis is not transferred, this is normal:

```text
health starts as WARN while history warms up
realtime keys appear after WebSocket data starts flowing
liquidation runtime keys appear only after Bybit liquidation events arrive
```

## 6. Configure firewall

```bash
sudo ufw allow OpenSSH
sudo ufw allow 8000/tcp
sudo ufw enable
```

## 7. Add swap

```bash
sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

## 8. Install systemd service

```bash
sudo cp /opt/bybit/deploy/bybit-scanner.service /etc/systemd/system/bybit-scanner.service
sudo systemctl daemon-reload
sudo systemctl enable bybit-scanner
sudo systemctl start bybit-scanner
```

Logs:

```bash
journalctl -u bybit-scanner -f
```

Restart:

```bash
sudo systemctl restart bybit-scanner
```

Stop:

```bash
sudo systemctl stop bybit-scanner
```

## 9. Verify after start

Open:

```text
http://SERVER_IP:8000/
http://SERVER_IP:8000/health-report
http://SERVER_IP:8000/api/health-report
http://SERVER_IP:8000/api/liquidation-events/recent
```

CLI checks:

```bash
systemctl status bybit-scanner --no-pager
journalctl -u bybit-scanner -n 100 --no-pager
redis-cli keys "health:heartbeat:*"
redis-cli hgetall system:metrics
redis-cli hgetall realtime:BTCUSDT
redis-cli keys "liq:events:*"
redis-cli keys "cmc:context:*"
curl http://127.0.0.1:8000/api/health-report
curl http://127.0.0.1:8000/api/liquidation-events/recent
```

SQLite migration checks:

```bash
sudo -u bybit sqlite3 /opt/bybit/data/events.db ".tables"
sudo -u bybit sqlite3 /opt/bybit/data/events.db "SELECT COUNT(*) FROM events;"
sudo -u bybit sqlite3 /opt/bybit/data/events.db "SELECT COUNT(*) FROM liquidation_events;"
```

Expected tables include:

```text
events
event_outcomes
event_stats_cache
liquidation_events
liquidation_event_outcomes
liquidation_event_stats_cache
```

Healthy target:

```text
overall_status: OK or WARN
configured symbols: 100
fresh realtime symbols: near 100
msgs_per_sec > 0
Streamer: OK
Engine: OK
Redis: OK
```

Liquidation AI is healthy when:

```text
/api/liquidation-events/recent returns JSON
scanner log contains "Liquidation event cycle complete"
data/events.db contains liquidation_events, liquidation_event_outcomes, liquidation_event_stats_cache
```

## 10. Important performance note

With 100 symbols, `loop_latency_ms` can be high on 2 CPU / 4 GB VPS.

Expected ranges:

```text
< 5000 ms      good
5000-10000 ms  acceptable
10000-20000 ms high load
> 20000 ms     optimize or reduce symbols
```

If health report is `WARN` only because of loop latency, the app is running but needs optimization or stronger VPS.

## 11. SQLite runtime data

Do not delete or reset:

```text
data/events.db
```

This file stores the long-term statistical history used by:

```text
Statistical Events
Liquidation AI Statistical Agent
```

Back it up before redeploying or moving the server:

```bash
sudo systemctl stop bybit-scanner
sudo -u bybit cp /opt/bybit/data/events.db /opt/bybit/data/events.db.backup
sudo systemctl start bybit-scanner
```

## 12. Final Migration Checklist

Before switching traffic/users to the VPS:

```text
Redis service is running
.env exists and has correct secrets
data/events.db exists and is owned by bybit
Python venv is installed
systemd service starts
/health returns {"status":"ok"}
/api/health-report returns JSON
/api/liquidation-events/recent returns JSON
scanner log shows "Liquidation event cycle complete"
```

After successful VPS launch, keep the old Windows copy of `data/events.db` as a
backup until the VPS has been stable for at least one trading session.
