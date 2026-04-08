# 🚨 Solana New Token Alert Bot

Real-time Telegram alerts for newly created token mints on Solana mainnet. Monitors the Token Program via WebSocket, filters by liquidity, and delivers structured alerts with on-chain metadata and safety checks.

---

## How it works

```
Solana Mainnet
     │
     │  WebSocket logsSubscribe
     ▼
Token Program logs ──► filter: initializeMint
     │
     ▼
Parse transaction
  ├── Mint address (from inner instructions)
  ├── Creator / fee payer
  └── On-chain mint info (decimals, supply, freeze authority)
     │
     ▼
Helius DAS API ──► token name, symbol, mutability
     │
     ▼
DexScreener API ──► pool liquidity (USD → SOL)
     │
     ├── liquidity < MIN_SOL_LIQUIDITY? ──► skip (dust filter)
     │
     ▼
Telegram alert 🚨
```

---

## Alert format

Each alert sent to Telegram includes:

| Field | Description |
|---|---|
| Name / Symbol | Token metadata from on-chain |
| Mint address | Clickable, copyable |
| Creator | Fee payer wallet |
| Supply | Adjusted for decimals |
| Liquidity | SOL value from best pool |
| Freeze authority | ⚠️ flagged if present |
| Mutability | ⚠️ flagged if mutable |
| Links | Birdeye · Solscan · DexScreener |

---

## Quickstart

### 1. Clone and install

```bash
git clone https://github.com/YOUR_USERNAME/solana-token-alert.git
cd solana-token-alert
pip install aiohttp
```

### 2. Set environment variables

```bash
export TELEGRAM_BOT_TOKEN="your_token_from_botfather"
export TELEGRAM_CHAT_ID="your_chat_or_group_id"
export HELIUS_API_KEY="your_helius_api_key"
```

Get a free Helius API key at [helius.dev](https://helius.dev).  
Create a Telegram bot via [@BotFather](https://t.me/BotFather).

### 3. Run

```bash
python solana_token_alert.py
```

---

## Configuration

Edit these constants at the top of `solana_token_alert.py`:

| Variable | Default | Description |
|---|---|---|
| `MIN_SOL_LIQUIDITY` | `1.0` | Minimum pool liquidity in SOL. Tokens below this are ignored. |
| `TOKEN_PROGRAM_ID` | SPL Token | Standard SPL Token Program address |
| `TOKEN_2022_PROGRAM_ID` | Token-2022 | Token Extensions program (extend as needed) |

---

## Tech stack

| Component | Library / Service |
|---|---|
| Async runtime | `asyncio` + `aiohttp` |
| RPC / WebSocket | [Helius](https://helius.dev) mainnet |
| Token metadata | Helius DAS API (`getAsset`) |
| Liquidity data | DexScreener public API |
| SOL price | CoinGecko public API |
| Alerts | Telegram Bot API |

---

## Running on a VPS (recommended)

```bash
# Keep alive with screen or tmux
screen -S token-alert
python solana_token_alert.py

# Detach: Ctrl+A then D
# Reattach: screen -r token-alert
```

Or use `systemd` for production:

```ini
# /etc/systemd/system/token-alert.service
[Unit]
Description=Solana Token Alert Bot
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/solana-token-alert
ExecStart=/usr/bin/python3 solana_token_alert.py
Restart=always
EnvironmentFile=/home/ubuntu/solana-token-alert/.env

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable token-alert
sudo systemctl start token-alert
sudo systemctl status token-alert
```

---

## Notes

- The bot automatically reconnects if the WebSocket drops.
- A deduplication set (`seen_sigs`) prevents double-alerts; it resets after 5,000 entries.
- Liquidity check uses a 2-second delay after tx confirmation to allow pool data to propagate.
- Token-2022 (Extensions) support can be added by adding a second `logsSubscribe` for `TOKEN_2022_PROGRAM_ID`.

---

## License

MIT
