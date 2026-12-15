# Installation and deployment (free)

The phone needs to reach the backend over **HTTPS** at an address that does not change. Two free ways:

| | A. Free cloud server | B. Your own PC + free ngrok tunnel (**running now**) |
|---|---|---|
| Cost | $0 (Oracle Cloud "Always Free"; needs a card for identity, never charged) | $0 |
| Runs when your PC is off | Yes | No: no signals while the PC is off or asleep |
| Address | Fixed, free: `yourname.duckdns.org` | Fixed, free: `sleek-chess-demanding.ngrok-free.dev` |
| Limits | None that matter | 20,000 requests and 1 GB a month (enough for about 12–15 phones) |
| Status | Oracle had no free capacity in Dec 2026; retry later | Running, starts at boot |

---

## A. Free cloud server: step by step

### 1. Create the server (about 20 minutes, once)
1. Go to **cloud.oracle.com → Sign up**. Choose your home region. Verify your card (no charge for
   Always Free resources).
2. Menu **☰ → Compute → Instances → Create instance**.
3. **Image:** Canonical Ubuntu 24.04. **Shape:** *VM.Standard.A1.Flex* (Always Free), 1 OCPU, 6 GB RAM.
4. Under **Add SSH keys**, choose *Generate a key pair* and **download the private key**.
5. Click **Create**. Copy the **Public IP address** shown.
6. Open ports 80 and 443: **Instance → Subnet → Default Security List → Add Ingress Rules**:
   Source `0.0.0.0/0`, TCP, destination ports `80,443`.

### 2. Get a free address (5 minutes)
1. Go to **duckdns.org**, sign in, type a name (e.g. `goldnewsai`), **add domain**.
2. Paste the server's public IP into **current ip**, then **update ip**.
   Your address is now `goldnewsai.duckdns.org`.

### 3. Install the app on the server (10 minutes)
On your PC, in a terminal (the key file is the one from step 1.4):
```bash
ssh -i ~/Downloads/ssh-key.key ubuntu@YOUR_SERVER_IP
# on the server:
sudo iptables -I INPUT 6 -p tcp --dport 80 -j ACCEPT && sudo iptables -I INPUT 6 -p tcp --dport 443 -j ACCEPT
sudo netfilter-persistent save
sudo git clone https://github.com/ramadhaniwanjenja/kancybot.git /opt/gold-news-ai   # this repo (push your changes first)
sudo bash /opt/gold-news-ai/newsapp/deploy/setup-server.sh goldnewsai.duckdns.org
```
The first run stops and asks you to edit `.env`:
```bash
sudo nano /opt/gold-news-ai/newsapp/backend/.env     # set ADMIN_EMAIL and ADMIN_PASSWORD, save
sudo bash /opt/gold-news-ai/newsapp/deploy/setup-server.sh goldnewsai.duckdns.org
```
Then **delete the ADMIN_PASSWORD line** from `.env`. It is only needed once.

Open `https://goldnewsai.duckdns.org/admin` and sign in.

### 4. Updating later
```bash
cd /opt/gold-news-ai && sudo git pull
cd newsapp/backend && sudo -u gna .venv/bin/pip install -q -e . && sudo -u gna .venv/bin/alembic upgrade head
cd ../admin && sudo npm ci && sudo npm run build
sudo systemctl restart gold-news-ai
```

### Useful commands on the server
| What | Command |
|---|---|
| Is it running? | `systemctl status gold-news-ai` |
| Live log | `journalctl -u gold-news-ai -f` |
| Run research now | `cd /opt/gold-news-ai/newsapp/backend && sudo -u gna .venv/bin/python -m gna.cli run CPI-20270113` |
| Re-run the study | `sudo -u gna .venv/bin/python -m gna.research.study` then restart |
| Database backup | `sudo -u postgres pg_dump gna > gna-$(date +%F).sql` |

---

## B. Your own PC + free ngrok tunnel (what runs now)

This is set up and running. Everything about it (the fixed address, the free limits, counting requests,
everyday commands, fixing problems) is in **[09-RUNNING-ON-YOUR-PC.md](09-RUNNING-ON-YOUR-PC.md)**.

To set it up again on another PC:
1. Install the backend (see "Local development" below) and ngrok (`ngrok.com/download`, free account).
2. `ngrok config add-authtoken YOUR_TOKEN`
3. Copy the two service files from `~/.config/systemd/user/` (`gold-news-ai.service`,
   `gold-news-ai-ngrok.service`) and change the address in the ngrok one to your own free static domain
   (ngrok dashboard → **Domains**).
4. `systemctl --user daemon-reload && systemctl --user enable --now gold-news-ai gold-news-ai-ngrok`
5. `loginctl enable-linger $USER` so they start at boot without logging in.

Never also run `ngrok http …` by hand with the same address. Only one can hold it.

---

## The Android app (APK)

### Install on a phone

**Updating from 1.0.0:** just install 1.1.0 over it (same signing key). You stay signed in and the server
address is kept.

1. Copy `gold-news-ai-1.1.0.apk` (from `newsapp/release/`) to the phone (USB, Google Drive, WhatsApp to yourself…).
2. Tap it. Android asks to **allow installs from this source**: allow it for that app (Files, Drive…).
3. Open **Gold News AI**. Tap **Server** at the bottom of the sign-in screen and enter your address
   **only the address**, with nothing after it: `https://sleek-chess-demanding.ngrok-free.dev`. It is saved, so
   you only do this once. (If you paste an address ending in `/admin`, the app now removes that part.)
4. **Create an account**, or sign in. New users see *Waiting for approval* until the admin approves them
   in the app's **Admin** tab (**Users → Waiting → Approve**) or in the web dashboard.
5. Allow notifications when asked.

### Build it yourself
```bash
cd newsapp/app
flutter build apk --release --dart-define=API_BASE=https://goldnewsai.duckdns.org
# output: build/app/outputs/flutter-apk/app-release.apk
```
With `API_BASE` built in, users don't have to type the server address.

**Signing key.** The release key is `~/.goldnewsai/upload-keystore.jks`. Its passwords are in
`newsapp/app/android/key.properties`, with a copy in `~/.goldnewsai/key.properties.backup`.
**Back up both files somewhere safe (e.g. a USB stick).** If the key is lost, phones cannot install
updates over the current app; users would have to uninstall first. Never commit or share them.

### Optional: instant push with Firebase (free)
Without Firebase the app checks every hour, which is enough for signals made 6 hours ahead.
For instant push:
1. **console.firebase.google.com → Add project** (Analytics off) → **Add app → Android**, package
   `com.goldnewsai.gold_news_ai`.
2. **Project settings → General:** note *Web API key*, *App ID*, *Project number* (= sender id),
   *Project ID*.
3. **Project settings → Service accounts → Generate new private key.** Copy the JSON file to the server
   (e.g. `/opt/gold-news-ai/newsapp/backend/firebase.json`, owner `gna`, mode 600). Set
   `FCM_SERVICE_ACCOUNT_FILE=/opt/gold-news-ai/newsapp/backend/firebase.json` in `.env` and restart.
4. Rebuild the APK with
   `--dart-define=FCM_API_KEY=… --dart-define=FCM_APP_ID=… --dart-define=FCM_SENDER_ID=… --dart-define=FCM_PROJECT_ID=…`.

---

## Local development
```bash
cd newsapp/backend
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env    # fill JWT_SECRET, ADMIN_EMAIL, ADMIN_PASSWORD
.venv/bin/alembic upgrade head && .venv/bin/python -m gna.cli create-admin && .venv/bin/python -m gna.cli sync-calendar
PYTHONPATH= .venv/bin/uvicorn gna.main:app --reload
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH= .venv/bin/python -m pytest   # tests
cd ../admin && npm install && npm run build                                  # dashboard → /admin
```
`PYTHONPATH=` and `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` keep this machine's ROS packages out of the way.
