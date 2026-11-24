"""Simulates normal (healthy) traffic for a small fictional e-commerce system.

A "request" is one user action, such as browsing products or placing an order.
Each request touches several services, and every log line it creates shares
the same trace_id. Real systems log like this, and later LogLens can use the
trace_id to see which services were involved in the same request.

Everything uses a random number generator ("rng") that is created from a seed.
Same seed -> exactly the same logs. This makes our experiments repeatable.
"""

import random
from datetime import datetime, timedelta

# One log entry is a plain dictionary with these keys:
#   timestamp, level, service, message, trace_id
LogEntry = dict

# ---------------------------------------------------------------------------
# Settings for the fake system
# ---------------------------------------------------------------------------

CATEGORIES = ["shoes", "books", "toys", "phones", "kitchen"]

# Share of requests that are "place an order" (the rest are "browse products")
ORDER_SHARE = 0.3

# Healthy systems are never perfectly quiet. A few warnings and errors happen
# all the time. LogLens must learn to ignore this background noise.
SLOW_QUERY_CHANCE = 0.005  # 0.5% of database queries are slow
SLOW_GATEWAY_CHANCE = 0.003  # 0.3% of requests are noticeably slow
CARD_DECLINED_CHANCE = 0.02  # 2% of payments are declined (a normal business event)


# ---------------------------------------------------------------------------
# Small helper functions
# ---------------------------------------------------------------------------


def make_entry(
    timestamp: datetime, level: str, service: str, message: str, trace_id: str
) -> LogEntry:
    """Create one log entry."""
    return {
        "timestamp": timestamp,
        "level": level,
        "service": service,
        "message": message,
        "trace_id": trace_id,
    }


def new_trace_id(rng: random.Random) -> str:
    """Create a random 8-character ID, like a1b2c3d4."""
    return f"{rng.getrandbits(32):08x}"


def random_delay(rng: random.Random, low_ms: int, high_ms: int) -> timedelta:
    """A random short pause, used for the time between two services handling a request."""
    return timedelta(milliseconds=rng.randint(low_ms, high_ms))


def database_entry(
    rng: random.Random, now: datetime, table: str, trace_id: str
) -> tuple[LogEntry, int]:
    """Create the database log line. Returns the entry and how long the query took (ms).

    Queries are usually fast. Rarely, one is slow and logs a WARN.
    """
    if rng.random() < SLOW_QUERY_CHANCE:
        duration_ms = rng.randint(500, 900)
        message = f"Slow query: {duration_ms} ms (table={table})"
        return make_entry(now, "WARN", "postgres-proxy", message, trace_id), duration_ms

    duration_ms = rng.randint(3, 40)
    message = f"Query executed in {duration_ms} ms (table={table})"
    return make_entry(now, "INFO", "postgres-proxy", message, trace_id), duration_ms


def gateway_finished_entry(
    rng: random.Random,
    start: datetime,
    now: datetime,
    request_name: str,
    status: int,
    trace_id: str,
) -> LogEntry:
    """The api-gateway line that is written when a request is finished."""
    # Occasionally a request is slow for no special reason.
    if rng.random() < SLOW_GATEWAY_CHANCE:
        now += timedelta(milliseconds=rng.randint(800, 1500))

    duration_ms = int((now - start).total_seconds() * 1000)

    # Errors (status 400 and above) and very slow requests are warnings.
    level = "INFO"
    if status >= 400 or duration_ms > 1000:
        level = "WARN"

    message = f"{request_name} completed status={status} in {duration_ms} ms"
    return make_entry(now, level, "api-gateway", message, trace_id)


# ---------------------------------------------------------------------------
# The two kinds of request
# ---------------------------------------------------------------------------


def simulate_browse_request(rng: random.Random, start: datetime) -> list[LogEntry]:
    """A user looks at a product list. Touches: api-gateway, inventory, postgres-proxy."""
    trace_id = new_trace_id(rng)
    category = rng.choice(CATEGORIES)
    request_name = f"GET /api/products?category={category}"
    entries = []

    # 1. The gateway receives the request.
    now = start
    entries.append(make_entry(now, "INFO", "api-gateway", f"{request_name} received", trace_id))

    # 2. The inventory service starts loading products.
    now += random_delay(rng, 2, 15)
    message = f"Loading products for category {category}"
    entries.append(make_entry(now, "INFO", "inventory", message, trace_id))

    # 3. The database answers the query.
    now += random_delay(rng, 2, 15)
    db_entry, query_ms = database_entry(rng, now, "products", trace_id)
    entries.append(db_entry)
    now += timedelta(milliseconds=query_ms)

    # 4. The gateway sends the answer back.
    now += random_delay(rng, 2, 15)
    entries.append(gateway_finished_entry(rng, start, now, request_name, 200, trace_id))
    return entries


def simulate_order_request(rng: random.Random, start: datetime) -> list[LogEntry]:
    """A user places an order. Touches 5 services: gateway, orders, inventory, database, payments."""
    trace_id = new_trace_id(rng)
    customer_id = rng.randint(1000, 9999)
    order_id = rng.randint(100000, 999999)
    sku = f"SKU-{rng.randint(1000, 1999)}"
    quantity = rng.randint(1, 3)
    amount = rng.uniform(5, 200)
    request_name = "POST /api/orders"
    entries = []

    # 1. The gateway receives the request.
    now = start
    entries.append(make_entry(now, "INFO", "api-gateway", f"{request_name} received", trace_id))

    # 2. The orders service starts creating the order.
    now += random_delay(rng, 2, 15)
    message = f"Creating order {order_id} for customer {customer_id}"
    entries.append(make_entry(now, "INFO", "orders-api", message, trace_id))

    # 3. The inventory service reserves the stock.
    now += random_delay(rng, 2, 15)
    message = f"Reserved {quantity} x {sku} for order {order_id}"
    entries.append(make_entry(now, "INFO", "inventory", message, trace_id))

    # 4. The order is saved in the database.
    now += random_delay(rng, 2, 15)
    db_entry, query_ms = database_entry(rng, now, "orders", trace_id)
    entries.append(db_entry)
    now += timedelta(milliseconds=query_ms)

    # 5. The payment is charged. Sometimes the card is declined (normal business).
    now += random_delay(rng, 20, 120)
    if rng.random() < CARD_DECLINED_CHANCE:
        message = f"Card declined for order {order_id}"
        entries.append(make_entry(now, "ERROR", "payments", message, trace_id))
        status = 402
    else:
        message = f"Payment authorized for order {order_id} amount={amount:.2f}"
        entries.append(make_entry(now, "INFO", "payments", message, trace_id))
        status = 201

    # 6. The gateway sends the answer back.
    now += random_delay(rng, 2, 15)
    entries.append(gateway_finished_entry(rng, start, now, request_name, status, trace_id))
    return entries


# ---------------------------------------------------------------------------
# The main function: many requests over a period of time
# ---------------------------------------------------------------------------


def generate_normal_logs(
    rng: random.Random,
    start: datetime,
    duration_minutes: int,
    requests_per_second: float,
) -> list[LogEntry]:
    """Generate healthy logs for the given time period, sorted by time."""
    end = start + timedelta(minutes=duration_minutes)
    entries: list[LogEntry] = []

    now = start
    while True:
        # Real requests do not arrive at perfectly equal intervals.
        # expovariate() gives random gaps with the right average
        # (this is how "random arrivals" are modelled in statistics).
        now += timedelta(seconds=rng.expovariate(requests_per_second))
        if now >= end:
            break

        if rng.random() < ORDER_SHARE:
            entries.extend(simulate_order_request(rng, now))
        else:
            entries.extend(simulate_browse_request(rng, now))

    # Requests overlap in time, so the lines must be sorted into time order.
    entries.sort(key=lambda entry: entry["timestamp"])
    return entries
