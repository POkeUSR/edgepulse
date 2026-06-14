import ccxt

# Connect to Bybit.
exchange = ccxt.bybit()

# Fetch FIL/USDT data.
ticker = exchange.fetch_ticker("FIL/USDT")

# Current price.
price = ticker["last"]

# 24-hour volume.
volume = ticker["quoteVolume"]

# 24-hour price change.
change = ticker["percentage"]

print(f"FIL PRICE: ${price}")
print(f"24H CHANGE: {change:.2f}%")
print(f"24H VOLUME: ${volume:,.0f}")
