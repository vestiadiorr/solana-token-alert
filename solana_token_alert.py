"""
Solana New Token Alert Bot
Monitors Solana for newly created token mints and sends alerts to Telegram.
Uses Helius RPC (recommended) or public RPC with websocket subscription.
"""

import asyncio
import aiohttp
import json
import logging
import os
from datetime import datetime
from dataclasses import dataclass
from typing import Optional

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
log = logging.getLogger(__name__)

# ── Config ────────────────────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "YOUR_BOT_TOKEN")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID",   "YOUR_CHAT_ID")
HELIUS_API_KEY     = os.getenv("HELIUS_API_KEY",      "YOUR_HELIUS_KEY")

# GMGN API — auto-detected from ~/.config/gmgn/.env or GMGN_API_KEY env var
def _load_gmgn_key() -> str:
    """Load GMGN API key from ~/.config/gmgn/.env or environment."""
    env_file = os.path.expanduser("~/.config/gmgn/.env")
    if os.path.exists(env_file):
        with open(env_file) as f:
            for line in f:
                line = line.strip()
                if line.startswith("GMGN_API_KEY="):
                    return line.split("=", 1)[1]
    return os.getenv("GMGN_API_KEY", "")

GMGN_API_KEY = _load_gmgn_key()
GMGN_BASE_URL = "https://gmgn.ai"

RPC_WS_URL   = f"wss://mainnet.helius-rpc.com/?api-key={HELIUS_API_KEY}"
RPC_HTTP_URL = f"https://mainnet.helius-rpc.com/?api-key={HELIUS_API_KEY}"

# Token Program on Solana
TOKEN_PROGRAM_ID      = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM_ID = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"

# Minimum liquidity filter (in SOL) – ignore dust tokens
MIN_SOL_LIQUIDITY = 1.0

# ── Data model ────────────────────────────────────────────────────────────────
@dataclass
class TokenInfo:
    mint: str
    name: str
    symbol: str
    decimals: int
    supply: int
    creator: str
    signature: str
    timestamp: str
    liquidity_sol: Optional[float] = None
    is_mutable: bool = True
    has_freeze_authority: bool = False
    # GMGN stats (populated by get_gmgn_stats)
    holder_count: Optional[int] = None
    smart_money_count: Optional[int] = None
    kol_count: Optional[int] = None
    volume_24h_usd: Optional[float] = None
    buy_volume_24h_usd: Optional[float] = None
    sell_volume_24h_usd: Optional[float] = None
    top_10_holder_rate: Optional[float] = None


# ── GMGN API ──────────────────────────────────────────────────────────────────
async def get_gmgn_stats(
    session: aiohttp.ClientSession, mint: str
) -> dict:
    """Fetch holder count, smart money, KOL, volume, concentration from GMGN."""
    if not GMGN_API_KEY:
        return {}
    url = f"{GMGN_BASE_URL}/v1/token/info"
    params = {"chain": "sol", "address": mint}
    headers = {"X-API-KEY": GMGN_API_KEY, "X-Secret-Key": GMGN_API_KEY}
    try:
        async with session.get(
            url, params=params, headers=headers, timeout=aiohttp.ClientTimeout(total=10)
        ) as resp:
            if resp.status != 200:
                log.debug(f"GMGN token info HTTP {resp.status} for {mint[:8]}...")
                return {}
            data = await resp.json()
            return data.get("data", data) if isinstance(data, dict) else {}
    except Exception as e:
        log.debug(f"GMGN fetch error ({mint[:8]}...): {e}")
        return {}


def _fmt_vol(usd: Optional[float]) -> str:
    """Format USD volume compactly."""
    if usd is None:
        return "n/a"
    if usd >= 1_000_000:
        return f"${usd / 1_000_000:.1f}M"
    if usd >= 1_000:
        return f"${usd / 1_000:.1f}K"
    return f"${usd:,.0f}"


def _apply_gmgn_stats(token: TokenInfo, info: dict) -> None:
    """Populate TokenInfo with GMGN fields from a token info response."""
    if not info:
        return
    token.holder_count = info.get("holder_count")
    token.volume_24h_usd = info.get("liquidity")  # use liquidity as proxy
    # Price object has 24h volume
    price = info.get("price", {})
    token.volume_24h_usd = price.get("volume_24h")
    token.buy_volume_24h_usd = price.get("buy_volume_24h")
    token.sell_volume_24h_usd = price.get("sell_volume_24h")
    wallet_tags = info.get("wallet_tags_stat", {})
    token.smart_money_count = wallet_tags.get("smart_wallets")
    token.kol_count = wallet_tags.get("renowned_wallets")
    stat = info.get("stat", {})
    token.top_10_holder_rate = stat.get("top_10_holder_rate")


# ── Telegram ──────────────────────────────────────────────────────────────────
async def send_telegram(session: aiohttp.ClientSession, token: TokenInfo):
    liquidity_str = (
        f"${token.liquidity_sol:,.2f} SOL" if token.liquidity_sol else "Unknown"
    )
    freeze_warn = "⚠️ FREEZE AUTH" if token.has_freeze_authority else "✅ No freeze"
    mutable_warn = "⚠️ Mutable" if token.is_mutable else "✅ Immutable"

    # GMGN market stats block (only shown when data available)
    gmgn_lines = ""
    if token.holder_count is not None:
        sm = str(token.smart_money_count) if token.smart_money_count else "0"
        kol = str(token.kol_count) if token.kol_count else "0"
        gmgn_lines = (
            f"\n*Market:*\n"
            f"  Holders: {token.holder_count:,}\n"
            f"  Smart Money: {sm}  |  KOL: {kol}\n"
            f"  Vol 24h: {_fmt_vol(token.volume_24h_usd)}  "
            f"(B: {_fmt_vol(token.buy_volume_24h_usd)} / S: {_fmt_vol(token.sell_volume_24h_usd)})\n"
        )
        if token.top_10_holder_rate is not None:
            gmgn_lines += f"  Top-10 hold: {token.top_10_holder_rate * 100:.1f}%\n"

    text = (
        f"🚨 *New Token Detected*\n\n"
        f"*Name:*    {token.name or 'Unknown'}\n"
        f"*Symbol:*  {token.symbol or '???'}\n"
        f"*Mint:*    `{token.mint}`\n"
        f"*Creator:* `{token.creator}`\n\n"
        f"*Supply:*     {token.supply:,}\n"
        f"*Decimals:*   {token.decimals}\n"
        f"*Liquidity:*  {liquidity_str}\n"
        f"*Checks:*\n"
        f"  {freeze_warn}\n"
        f"  {mutable_warn}\n"
        f"{gmgn_lines}"
        f"*Time:* {token.timestamp}\n\n"
        f"🔗 [Birdeye](https://birdeye.so/token/{token.mint}) | "
        f"[Solscan](https://solscan.io/token/{token.mint}) | "
        f"[DexScreener](https://dexscreener.com/solana/{token.mint})"
    )

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "Markdown",
        "disable_web_page_preview": True,
    }
    try:
        async with session.post(url, json=payload) as resp:
            if resp.status == 200:
                log.info(f"Alert sent: {token.symbol} ({token.mint[:8]}...)")
            else:
                body = await resp.text()
                log.warning(f"Telegram error {resp.status}: {body}")
    except Exception as e:
        log.error(f"Failed to send Telegram alert: {e}")


# ── RPC helpers ───────────────────────────────────────────────────────────────
async def rpc_post(session: aiohttp.ClientSession, method: str, params: list) -> dict:
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    async with session.post(RPC_HTTP_URL, json=payload) as resp:
        data = await resp.json()
        return data.get("result", {})


async def get_token_metadata(session: aiohttp.ClientSession, mint: str) -> dict:
    """Fetch token metadata via Helius DAS API."""
    url = f"https://mainnet.helius-rpc.com/?api-key={HELIUS_API_KEY}"
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getAsset",
        "params": {"id": mint},
    }
    try:
        async with session.post(url, json=payload) as resp:
            data = await resp.json()
            return data.get("result", {})
    except Exception:
        return {}


async def get_mint_info(session: aiohttp.ClientSession, mint: str) -> dict:
    result = await rpc_post(
        session,
        "getParsedAccountInfo",
        [mint, {"encoding": "jsonParsed"}],
    )
    try:
        return result["value"]["data"]["parsed"]["info"]
    except (KeyError, TypeError):
        return {}


async def get_sol_liquidity(session: aiohttp.ClientSession, mint: str) -> Optional[float]:
    """Check Raydium/Orca pool SOL balance as a liquidity proxy."""
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{mint}"
        async with session.get(url) as resp:
            if resp.status != 200:
                return None
            data = await resp.json()
            pairs = data.get("pairs") or []
            if not pairs:
                return None
            # Take highest liquidity pair
            best = max(pairs, key=lambda p: p.get("liquidity", {}).get("usd", 0))
            usd = best.get("liquidity", {}).get("usd", 0)
            sol_price = await get_sol_price(session)
            return round(usd / sol_price, 2) if sol_price else None
    except Exception:
        return None


async def get_sol_price(session: aiohttp.ClientSession) -> float:
    try:
        url = "https://api.coingecko.com/api/v3/simple/price?ids=solana&vs_currencies=usd"
        async with session.get(url) as resp:
            data = await resp.json()
            return data["solana"]["usd"]
    except Exception:
        return 150.0  # fallback price


async def parse_new_token(
    session: aiohttp.ClientSession, signature: str, log_data: list
) -> Optional[TokenInfo]:
    """Parse transaction to extract new token mint details."""
    try:
        result = await rpc_post(
            session,
            "getParsedTransaction",
            [signature, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0}],
        )
        if not result:
            return None

        # Find the newly created mint account
        post_token_balances = result.get("meta", {}).get("postTokenBalances", [])
        account_keys = result.get("transaction", {}).get("message", {}).get("accountKeys", [])

        mint_address = None
        creator = None

        # Creator is typically the fee payer
        if account_keys:
            creator = account_keys[0].get("pubkey", "Unknown")

        # Extract mint from post token balances or inner instructions
        inner_instructions = result.get("meta", {}).get("innerInstructions", [])
        for inner in inner_instructions:
            for ix in inner.get("instructions", []):
                parsed = ix.get("parsed", {})
                if parsed.get("type") == "initializeMint":
                    mint_address = parsed.get("info", {}).get("mint")
                    break
            if mint_address:
                break

        if not mint_address:
            return None

        # Get on-chain mint info
        mint_info = await get_mint_info(session, mint_address)
        if not mint_info:
            return None

        # Get metadata via Helius DAS
        meta = await get_token_metadata(session, mint_address)
        content = meta.get("content", {})
        meta_fields = content.get("metadata", {})

        name   = meta_fields.get("name", "Unknown")
        symbol = meta_fields.get("symbol", "???")

        decimals   = mint_info.get("decimals", 0)
        supply_raw = int(mint_info.get("supply", 0))
        supply     = supply_raw // (10 ** decimals) if decimals else supply_raw

        freeze_authority    = mint_info.get("freezeAuthority")
        has_freeze          = freeze_authority is not None
        is_mutable          = meta.get("mutable", True)

        timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")

        token = TokenInfo(
            mint=mint_address,
            name=name,
            symbol=symbol,
            decimals=decimals,
            supply=supply,
            creator=creator or "Unknown",
            signature=signature,
            timestamp=timestamp,
            is_mutable=is_mutable,
            has_freeze_authority=has_freeze,
        )

        # Liquidity check (async, non-blocking)
        token.liquidity_sol = await get_sol_liquidity(session, mint_address)

        # GMGN stats (holder count, smart money, KOL, volume)
        gmgn_info = await get_gmgn_stats(session, mint_address)
        _apply_gmgn_stats(token, gmgn_info)

        return token

    except Exception as e:
        log.debug(f"parse_new_token error ({signature[:8]}...): {e}")
        return None


# ── WebSocket listener ────────────────────────────────────────────────────────
async def subscribe_logs(session: aiohttp.ClientSession):
    """Subscribe to logs mentioning Token Program to catch initializeMint."""
    subscribe_msg = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "logsSubscribe",
        "params": [
            {"mentions": [TOKEN_PROGRAM_ID]},
            {"commitment": "confirmed"},
        ],
    }

    seen_sigs: set[str] = set()

    while True:
        try:
            async with aiohttp.ClientSession() as ws_session:
                async with ws_session.ws_connect(
                    RPC_WS_URL,
                    heartbeat=30,
                    max_msg_size=10 * 1024 * 1024,
                ) as ws:
                    await ws.send_json(subscribe_msg)
                    log.info("WebSocket connected — listening for new tokens...")

                    async for msg in ws:
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            continue
                        data = json.loads(msg.data)

                        # Only process notification messages
                        if data.get("method") != "logsNotification":
                            continue

                        value = data["params"]["result"]["value"]
                        logs  = value.get("logs", [])
                        sig   = value.get("signature", "")

                        if sig in seen_sigs:
                            continue

                        # Filter: must contain initializeMint instruction
                        is_new_mint = any(
                            "InitializeMint" in l or "initializeMint" in l
                            for l in logs
                        )
                        if not is_new_mint:
                            continue

                        seen_sigs.add(sig)
                        if len(seen_sigs) > 5000:
                            seen_sigs.clear()

                        log.info(f"New mint tx detected: {sig[:16]}...")
                        asyncio.create_task(process_token(session, sig, logs))

        except Exception as e:
            log.error(f"WebSocket error: {e} — reconnecting in 5s...")
            await asyncio.sleep(5)


async def process_token(
    session: aiohttp.ClientSession, signature: str, logs: list
):
    """Parse token and send alert if it passes filters."""
    await asyncio.sleep(2)  # brief delay for tx to finalize
    token = await parse_new_token(session, signature, logs)
    if not token:
        return

    # Filter: skip if liquidity too low
    if token.liquidity_sol is not None and token.liquidity_sol < MIN_SOL_LIQUIDITY:
        log.info(f"Skipped {token.symbol}: liquidity {token.liquidity_sol} SOL < {MIN_SOL_LIQUIDITY}")
        return

    await send_telegram(session, token)


# ── Entry point ───────────────────────────────────────────────────────────────
async def main():
    log.info("Starting Solana New Token Alert Bot...")
    log.info(f"Telegram chat: {TELEGRAM_CHAT_ID}")
    log.info(f"Min liquidity filter: {MIN_SOL_LIQUIDITY} SOL")

    async with aiohttp.ClientSession() as session:
        await subscribe_logs(session)


if __name__ == "__main__":
    asyncio.run(main())
