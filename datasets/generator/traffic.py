"""Simulates traffic for a small fictional e-commerce system.

A "request" is one user action, such as browsing products or placing an order.
Each request touches several services, and every log line it creates shares
the same trace_id. Real systems log like this, and later LogLens can use the
trace_id to see which services were involved in the same request.

Everything uses a random number generator ("rng") that is created from a seed.
Same seed -> exactly the same logs. This makes our experiments repeatable.

If an Incident is given, requests that happen during the incident go wrong
in the way the incident describes. Outside the incident, nothing changes.
"""

import random
from datetime import datetime, timedelta

from incidents import Incident

# One log entry is a plain dictionary with these keys:
#   timestamp, level, service, message, trace_id
# (trace_id is None for lines that do not belong to a request, such as deployment notices)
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

# How long a request waits for the database before giving up (during db_timeout)
DB_TIMEOUT_MS = 5000


# During a memory leak, orders start to crash once this share of the leak has passed.
LEAK_CRASH_START = 0.85


# ---------------------------------------------------------------------------
# Small helper functions
# ---------------------------------------------------------------------------


def make_entry(
    timestamp: datetime, level: str, service: str, message: str, trace_id: str | None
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


def is_incident_active(incident: Incident | None, name: str, moment: datetime) -> bool:
    """Is an incident of this kind (name) happening at this moment?"""
    return incident is not None and incident.name == name and incident.is_active(moment)


def database_entries(
    rng: random.Random,
    now: datetime,
    table: str,
    trace_id: str,
    incident: Incident | None = None,
) -> tuple[list[LogEntry], int, bool]:
    """Create the database log lines for one query.

    Returns three things:
      - the log entries
      - how long the query took (in milliseconds)
      - whether the query failed
    """
    # During the db_timeout incident the database is in trouble.
    if is_incident_active(incident, "db_timeout", now):
        if rng.random() < incident.failure_chance:
            # The query fails: the app waits for 5 seconds, then gives up.
            message = f"Connection pool exhausted, waiting for a free connection (table={table})"
            waiting = make_entry(now, "WARN", "postgres-proxy", message, trace_id)

            gave_up_at = now + timedelta(milliseconds=DB_TIMEOUT_MS)
            message = f"Connection timeout after {DB_TIMEOUT_MS} ms (table={table})"
            failure = make_entry(gave_up_at, "ERROR", "postgres-proxy", message, trace_id)
            return [waiting, failure], DB_TIMEOUT_MS, True

        # The query works, but it is very slow.
        duration_ms = rng.randint(800, 3000)
        message = f"Slow query: {duration_ms} ms (table={table})"
        entry = make_entry(now, "WARN", "postgres-proxy", message, trace_id)
        return [entry], duration_ms, False

    # Normal behaviour: usually fast, rarely slow.
    if rng.random() < SLOW_QUERY_CHANCE:
        duration_ms = rng.randint(500, 900)
        message = f"Slow query: {duration_ms} ms (table={table})"
        entry = make_entry(now, "WARN", "postgres-proxy", message, trace_id)
        return [entry], duration_ms, False

    duration_ms = rng.randint(3, 40)
    message = f"Query executed in {duration_ms} ms (table={table})"
    entry = make_entry(now, "INFO", "postgres-proxy", message, trace_id)
    return [entry], duration_ms, False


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

    # Server errors (500 and above) are errors.
    # Client problems (400 and above) and very slow requests are warnings.
    level = "INFO"
    if status >= 500:
        level = "ERROR"
    elif status >= 400 or duration_ms > 1000:
        level = "WARN"

    message = f"{request_name} completed status={status} in {duration_ms} ms"
    return make_entry(now, level, "api-gateway", message, trace_id)


def memory_leak_entries(
    rng: random.Random, now: datetime, incident: Incident | None, trace_id: str
) -> tuple[list[LogEntry], bool]:
    """Log lines from a leaking orders-api. Returns the entries and whether the order crashed.

    The leak grows slowly. The further into the incident, the more often a request is
    delayed by a long garbage collection pause (the memory is almost full). In the last
    part, some orders crash with an out-of-memory error.

    Outside the leak nothing happens and no random numbers are used, so the logs of the
    other scenarios stay exactly as they were.
    """
    if not is_incident_active(incident, "memory_leak", now):
        return [], False

    progress = incident.progress(now)
    entries = []

    # The chance of a warning grows from 0 to 1 over the incident.
    if rng.random() < progress:
        heap_percent = int(50 + 45 * progress)
        pause_ms = int(100 + 1900 * progress) + rng.randint(0, 100)
        message = f"Garbage collection pause {pause_ms} ms (heap usage {heap_percent}%)"
        entries.append(make_entry(now, "WARN", "orders-api", message, trace_id))

    # The chance of a crash is 0 until LEAK_CRASH_START, then grows to failure_chance.
    late = max(0.0, progress - LEAK_CRASH_START) / (1 - LEAK_CRASH_START)
    if rng.random() < incident.failure_chance * late:
        message = "OutOfMemoryError: Java heap space (heap usage 99%)"
        entries.append(make_entry(now, "ERROR", "orders-api", message, trace_id))
        return entries, True

    return entries, False


def restart_entries(incident: Incident | None) -> list[LogEntry]:
    """The restart notice that ends a memory leak (only for memory_leak)."""
    if incident is None or incident.name != "memory_leak":
        return []

    message = "Service restarted after running out of memory"
    return [make_entry(incident.end, "INFO", "orders-api", message, None)]


def deployment_entries(incident: Incident | None) -> list[LogEntry]:
    """Log lines that announce a deployment and its rollback (only for bad_deploy).

    These lines do not belong to any request, so their trace_id is None.
    """
    if incident is None or incident.name != "bad_deploy":
        return []

    started = "Deployment of version 2.4.1 started"
    finished = "Deployment of version 2.4.1 finished"
    rolled_back = "Rolled back to version 2.4.0"
    return [
        make_entry(incident.start, "INFO", "orders-api", started, None),
        make_entry(incident.start + timedelta(seconds=5), "INFO", "orders-api", finished, None),
        make_entry(incident.end, "INFO", "orders-api", rolled_back, None),
    ]


# ---------------------------------------------------------------------------
# The two kinds of request
# ---------------------------------------------------------------------------


def simulate_browse_request(
    rng: random.Random, start: datetime, incident: Incident | None = None
) -> list[LogEntry]:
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

    # 3. The database answers the query (or fails during an incident).
    now += random_delay(rng, 2, 15)
    db_entries, query_ms, db_failed = database_entries(rng, now, "products", trace_id, incident)
    entries.extend(db_entries)
    now += timedelta(milliseconds=query_ms)

    # If the database failed, the inventory service reports it and the request fails.
    if db_failed:
        message = f"Failed to load products for category {category}: database connection timeout"
        entries.append(make_entry(now, "ERROR", "inventory", message, trace_id))
        now += random_delay(rng, 2, 15)
        entries.append(gateway_finished_entry(rng, start, now, request_name, 503, trace_id))
        return entries

    # 4. The gateway sends the answer back.
    now += random_delay(rng, 2, 15)
    entries.append(gateway_finished_entry(rng, start, now, request_name, 200, trace_id))
    return entries


def simulate_order_request(
    rng: random.Random, start: datetime, incident: Incident | None = None
) -> list[LogEntry]:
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

    # During the bad_deploy incident the new release has a bug.
    # Some orders fail right here, before they reach inventory, the database or payments.
    if is_incident_active(incident, "bad_deploy", now) and rng.random() < incident.failure_chance:
        now += random_delay(rng, 2, 15)
        message = f"Unexpected null value while calculating total for order {order_id}"
        entries.append(make_entry(now, "ERROR", "orders-api", message, trace_id))
        now += random_delay(rng, 2, 15)
        entries.append(gateway_finished_entry(rng, start, now, request_name, 500, trace_id))
        return entries

    # During the memory_leak incident orders-api reports garbage collection pauses,
    # and near the end some orders crash.
    leak_entries, out_of_memory = memory_leak_entries(rng, now, incident, trace_id)
    entries.extend(leak_entries)
    if out_of_memory:
        now += random_delay(rng, 2, 15)
        entries.append(gateway_finished_entry(rng, start, now, request_name, 500, trace_id))
        return entries
    
    # 3. The inventory service reserves the stock.
    now += random_delay(rng, 2, 15)
    message = f"Reserved {quantity} x {sku} for order {order_id}"
    entries.append(make_entry(now, "INFO", "inventory", message, trace_id))

    # 4. The order is saved in the database (or the database fails during db_timeout).
    now += random_delay(rng, 2, 15)
    db_entries, query_ms, db_failed = database_entries(rng, now, "orders", trace_id, incident)
    entries.extend(db_entries)
    now += timedelta(milliseconds=query_ms)

    # If the database failed, the order cannot be saved. The payment is never attempted.
    if db_failed:
        message = f"Failed to create order {order_id}: database connection timeout"
        entries.append(make_entry(now, "ERROR", "orders-api", message, trace_id))
        now += random_delay(rng, 2, 15)
        entries.append(gateway_finished_entry(rng, start, now, request_name, 503, trace_id))
        return entries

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


def generate_logs(
    rng: random.Random,
    start: datetime,
    duration_minutes: int,
    requests_per_second: float,
    incident: Incident | None = None,
) -> list[LogEntry]:
    """Generate logs for the given time period, sorted by time.

    Pass an incident to make things go wrong during its time window.
    """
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
            entries.extend(simulate_order_request(rng, now, incident))
        else:
            entries.extend(simulate_browse_request(rng, now, incident))

    # Deployment notices (only for the bad_deploy incident; otherwise this adds nothing).
    entries.extend(deployment_entries(incident))
    entries.extend(restart_entries(incident))

    # Requests overlap in time, so the lines must be sorted into time order.
    entries.sort(key=lambda entry: entry["timestamp"])
    return entries
