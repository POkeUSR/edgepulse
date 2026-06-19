import os
import sys

from dotenv import load_dotenv
from loguru import logger

load_dotenv()

# Scanner symbols. Keep this list validated against Bybit spot streams.
SYMBOLS = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "XRPUSDT",
    "DOGEUSDT",
    "SUIUSDT",
    "PEPEUSDT",
    "FETUSDT",
    "RENDERUSDT",
    "STXUSDT",
    "AAVEUSDT",
    "HYPEUSDT",
    "MNTUSDT",
    "LITUSDT",
    "XAUTUSDT",
    "BTCUSDC",
    "ETHUSDC",
    "ETHBTC",
    "ELSAUSDT",
    "SKRUSDT",
    "SCORUSDT",
    "ENSOUSDT",
    "IPUSDT",
    "ASTERUSDT",
    "MONUSDT",
    "SENTUSDT",
    "FIGHTUSDT",
    "ADAUSDT",
    "BCHUSDT",
    "ZROUSDT",
    "CCUSDT",
    "XPLUSDT",
    "TRXUSDT",
    "LTCUSDT",
    "XRPUSDC",
    "BNBUSDT",
    "LINKUSDT",
    "AVAXUSDT",
    "DOTUSDT",
    "TONUSDT",
    "NEARUSDT",
    "APTUSDT",
    "ARBUSDT",
    "OPUSDT",
    "INJUSDT",
    "SEIUSDT",
    "TIAUSDT",
    "WLDUSDT",
    "FILUSDT",
    "ETCUSDT",
    "ATOMUSDT",
    "ALGOUSDT",
    "VETUSDT",
    "ICPUSDT",
    "GRTUSDT",
    "LDOUSDT",
    "UNIUSDT",
    "RUNEUSDT",
    "KASUSDT",
    "XLMUSDT",
    "JUPUSDT",
    "JTOUSDT",
    "PYTHUSDT",
    "ONDOUSDT",
    "PENDLEUSDT",
    "ENAUSDT",
    "EIGENUSDT",
    "STRKUSDT",
    "ZKUSDT",
    "BLURUSDT",
    "DYDXUSDT",
    "GMXUSDT",
    "WIFUSDT",
    "BONKUSDT",
    "FLOKIUSDT",
    "SHIBUSDT",
    "CRVUSDT",
    "MEMEUSDT",
    "ORDIUSDT",
    "SATSUSDT",
    "SNXUSDT",
    "BOMEUSDT",
    "NOTUSDT",
    "DOGSUSDT",
    "THETAUSDT",
    "MAVIAUSDT",
    "WOOUSDT",
    "PORTALUSDT",
    "JASMYUSDT",
    "GALAUSDT",
    "IMXUSDT",
    "SANDUSDT",
    "MANAUSDT",
    "AXSUSDT",
    "APEUSDT",
    "CHZUSDT",
    "EGLDUSDT",
    "FLOWUSDT",
    "QNTUSDT",
    "ENSUSDT",
]

# Web Server Settings
WEB_PORT = int(os.getenv("WEB_PORT", 8020))
DEMO_MODE = os.getenv("DEMO_MODE", "false").lower() == "true"

# Redis Connection Settings
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))
REDIS_DB = int(os.getenv("REDIS_DB", 0))
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", None)

# Bybit API Placeholders
BYBIT_API_KEY = os.getenv("BYBIT_API_KEY")
BYBIT_API_SECRET = os.getenv("BYBIT_API_SECRET")
BYBIT_TESTNET = os.getenv("BYBIT_TESTNET", "False").lower() == "true"

# Scoring Weights
SCORING_WEIGHTS = {
    "z_score": 0.34,
    "relative_strength": 0.33,
    "absorption": 0.0,
    "squeeze": 0.33,
}

# Beta Coefficient Thresholds for BTC Decoupling Logic
BETA_COEFFICIENT_THRESHOLDS = {
    "decoupling_high": 1.2,  # Above this, strong decoupling from BTC
    "decoupling_low": 0.8,  # Below this, strong coupling to BTC
    "neutral_high": 1.1,
    "neutral_low": 0.9,
}

# Wash Trading Filter Ratio
WASH_TRADING_RATIO = (
    10.0  # If volume / (bid_depth + ask_depth) > this, skip as potential wash trading
)

# Telegram Bot Settings (for alerts)
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
TELEGRAM_MIN_SCORE = float(os.getenv("TELEGRAM_MIN_SCORE", 100))

# Super alerts detect large price moves independently from the scoring engine.
SUPER_ALERT_ENABLED = os.getenv("SUPER_ALERT_ENABLED", "true").lower() == "true"
SUPER_ALERT_CHANGE_PCT = float(os.getenv("SUPER_ALERT_CHANGE_PCT", 5))
SUPER_ALERT_WINDOW_MINUTES = int(os.getenv("SUPER_ALERT_WINDOW_MINUTES", 15))
SUPER_ALERT_COOLDOWN_MINUTES = int(os.getenv("SUPER_ALERT_COOLDOWN_MINUTES", 30))
SUPER_ALERT_VOLUME_RATIO_MIN = float(os.getenv("SUPER_ALERT_VOLUME_RATIO_MIN", 1.5))
SUPER_ALERT_WARMUP_CYCLES = int(os.getenv("SUPER_ALERT_WARMUP_CYCLES", 2))

TELEGRAM_ALERTS_ENABLED = (
    os.getenv("TELEGRAM_ALERTS_ENABLED", "false").lower() == "true"
)
TELEGRAM_SEND_MAX_ATTEMPTS = int(os.getenv("TELEGRAM_SEND_MAX_ATTEMPTS", 3))
TELEGRAM_SEND_BACKOFF_SECONDS = float(os.getenv("TELEGRAM_SEND_BACKOFF_SECONDS", 2))

# BTC impulse alt-rotation research layer.
BTC_IMPULSE_ENABLED = os.getenv("BTC_IMPULSE_ENABLED", "true").lower() == "true"
BTC_IMPULSE_WINDOW = os.getenv("BTC_IMPULSE_WINDOW", "15m")
BTC_IMPULSE_THRESHOLD_PCT = float(os.getenv("BTC_IMPULSE_THRESHOLD_PCT", 1.0))
BTC_IMPULSE_COOLDOWN_MINUTES = int(os.getenv("BTC_IMPULSE_COOLDOWN_MINUTES", 15))
BTC_IMPULSE_MIN_ALT_EXCESS_PCT = float(os.getenv("BTC_IMPULSE_MIN_ALT_EXCESS_PCT", 3.0))
BTC_IMPULSE_BASKET_SIZE = int(os.getenv("BTC_IMPULSE_BASKET_SIZE", 10))
BTC_IMPULSE_TAKE_PROFIT_PCT = float(os.getenv("BTC_IMPULSE_TAKE_PROFIT_PCT", 10.0))
BTC_IMPULSE_STOP_LOSS_PCT = float(os.getenv("BTC_IMPULSE_STOP_LOSS_PCT", -3.0))

# Liquidation pressure alerts
LIQUIDATION_ALERT_ENABLED = (
    os.getenv("LIQUIDATION_ALERT_ENABLED", "true").lower() == "true"
)
LIQUIDATION_STREAM_ENABLED = (
    os.getenv("LIQUIDATION_STREAM_ENABLED", "true").lower() == "true"
)
LIQUIDATION_WINDOW_MINUTES = int(os.getenv("LIQUIDATION_WINDOW_MINUTES", 5))
LIQUIDATION_RETENTION_MINUTES = int(os.getenv("LIQUIDATION_RETENTION_MINUTES", 10))
LIQUIDATION_IMBALANCE_RATIO = float(os.getenv("LIQUIDATION_IMBALANCE_RATIO", 3))
LIQUIDATION_MIN_TOTAL_USD = float(os.getenv("LIQUIDATION_MIN_TOTAL_USD", 10_000))
LIQUIDATION_MIN_PRICE_CHANGE_PCT = float(
    os.getenv("LIQUIDATION_MIN_PRICE_CHANGE_PCT", 1.0)
)
LIQUIDATION_COOLDOWN_MINUTES = int(os.getenv("LIQUIDATION_COOLDOWN_MINUTES", 15))
LIQUIDATION_EVENT_ENABLED = (
    os.getenv("LIQUIDATION_EVENT_ENABLED", "true").lower() == "true"
)
LIQUIDATION_EVENT_COOLDOWN_MINUTES = int(
    os.getenv("LIQUIDATION_EVENT_COOLDOWN_MINUTES", 15)
)
LIQUIDATION_DECISION_WINDOW_MINUTES = int(
    os.getenv("LIQUIDATION_DECISION_WINDOW_MINUTES", 60)
)
LIQUIDATION_AI_CONTINUATION_THRESHOLD = float(
    os.getenv("LIQUIDATION_AI_CONTINUATION_THRESHOLD", 65)
)
LIQUIDATION_AI_MEAN_REVERSION_THRESHOLD = float(
    os.getenv("LIQUIDATION_AI_MEAN_REVERSION_THRESHOLD", 65)
)
LIQUIDATION_AI_HIGH_CONF_MIN_USD = float(
    os.getenv("LIQUIDATION_AI_HIGH_CONF_MIN_USD", 500_000)
)
LIQUIDATION_AI_TELEGRAM_ENABLED = (
    os.getenv("LIQUIDATION_AI_TELEGRAM_ENABLED", "false").lower() == "true"
)
LIQUIDATION_AI_MIN_CONFIDENCE = os.getenv(
    "LIQUIDATION_AI_MIN_CONFIDENCE", "HIGH"
).upper()
LIQUIDATION_AI_MIN_SAMPLE_SIZE = int(os.getenv("LIQUIDATION_AI_MIN_SAMPLE_SIZE", 50))
LIQUIDATION_BURST_ENABLED = (
    os.getenv("LIQUIDATION_BURST_ENABLED", "true").lower() == "true"
)
LIQUIDATION_BURST_IDLE_TIMEOUT_SECONDS = int(
    os.getenv("LIQUIDATION_BURST_IDLE_TIMEOUT_SECONDS", 15)
)
LIQUIDATION_BURST_MAX_LIFETIME_SECONDS = int(
    os.getenv("LIQUIDATION_BURST_MAX_LIFETIME_SECONDS", 60)
)
LIQUIDATION_BURST_COOLDOWN_SECONDS = int(
    os.getenv("LIQUIDATION_BURST_COOLDOWN_SECONDS", 60)
)
LIQUIDATION_BURST_MIN_TOTAL_USD = float(
    os.getenv("LIQUIDATION_BURST_MIN_TOTAL_USD", LIQUIDATION_MIN_TOTAL_USD)
)
LIQUIDATION_BURST_STORE_RAW_PRINTS = (
    os.getenv("LIQUIDATION_BURST_STORE_RAW_PRINTS", "true").lower() == "true"
)
LIQ_ZSCORE_WINDOW_HOURS = int(os.getenv("LIQ_ZSCORE_WINDOW_HOURS", 24))
LIQ_ZSCORE_LONG_WINDOW_HOURS = int(os.getenv("LIQ_ZSCORE_LONG_WINDOW_HOURS", 168))
VOLUME_ZSCORE_WINDOW_HOURS = int(os.getenv("VOLUME_ZSCORE_WINDOW_HOURS", 24))
VOLUME_ZSCORE_LONG_WINDOW_HOURS = int(os.getenv("VOLUME_ZSCORE_LONG_WINDOW_HOURS", 168))
VOLATILITY_ZSCORE_WINDOW_HOURS = int(os.getenv("VOLATILITY_ZSCORE_WINDOW_HOURS", 24))
LIQUIDATION_AI_WIN_RATE_THRESHOLD = float(
    os.getenv("LIQUIDATION_AI_WIN_RATE_THRESHOLD", 60)
)
LIQUIDATION_AI_STRONG_WIN_RATE_THRESHOLD = float(
    os.getenv("LIQUIDATION_AI_STRONG_WIN_RATE_THRESHOLD", 65)
)
LIQUIDATION_AI_EDGE_RATIO_MIN = float(os.getenv("LIQUIDATION_AI_EDGE_RATIO_MIN", 1.0))
LIQUIDATION_AI_EDGE_RATIO_STRONG = float(
    os.getenv("LIQUIDATION_AI_EDGE_RATIO_STRONG", 1.5)
)
LIQUIDATION_AI_MAX_SPREAD_PCT = float(os.getenv("LIQUIDATION_AI_MAX_SPREAD_PCT", 0.25))
LIQUIDATION_AI_SPREAD_ZSCORE_MAX = float(
    os.getenv("LIQUIDATION_AI_SPREAD_ZSCORE_MAX", 3.0)
)
LIQUIDATION_AI_MAX_DEPTH_DROP_PCT = float(
    os.getenv("LIQUIDATION_AI_MAX_DEPTH_DROP_PCT", 50)
)

# CoinMarketCap context cache for liquidation AI snapshots.
CMC_API_KEY = os.getenv("CMC_API_KEY")
CMC_CONTEXT_ENABLED = os.getenv("CMC_CONTEXT_ENABLED", "true").lower() == "true"
CMC_CONTEXT_TTL_SECONDS = int(os.getenv("CMC_CONTEXT_TTL_SECONDS", 300))

# Statistical event engine
HISTORY_LIMIT_MINUTES = int(os.getenv("HISTORY_LIMIT_MINUTES", 360))
EVENT_DB_PATH = os.getenv("EVENT_DB_PATH", "data/events.db")
STAT_EVENT_ENABLED = os.getenv("STAT_EVENT_ENABLED", "true").lower() == "true"
STAT_EVENT_MOVE_THRESHOLD_PCT = float(os.getenv("STAT_EVENT_MOVE_THRESHOLD_PCT", 6))
STAT_EVENT_VOLUME_RATIO_MIN = float(os.getenv("STAT_EVENT_VOLUME_RATIO_MIN", 1.5))
STAT_EVENT_COOLDOWN_MINUTES = int(os.getenv("STAT_EVENT_COOLDOWN_MINUTES", 60))

# OpenAI visual chart analysis
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_VISUAL_MODEL = os.getenv("OPENAI_VISUAL_MODEL", "gpt-4.1-mini")

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
LOG_FILE = os.getenv("LOG_FILE", "scanner.log")
LOG_FORMAT = "[{time}] [{level}] [{name}] {message}"

# Configure loguru with rotation
logger.remove()  # Remove default handler
logger.add(
    LOG_FILE,
    rotation="10 MB",
    retention="5 days",
    level=LOG_LEVEL,
    format=LOG_FORMAT,
)
logger.add(sys.stdout, level=LOG_LEVEL, format=LOG_FORMAT)


# Module tagging function
def get_logger(module_tag: str):
    return logger.bind(module=module_tag)


# Export main logger
main_logger = logger
