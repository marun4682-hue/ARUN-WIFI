import os
import json
import hmac
import hashlib
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Flask, request, jsonify, send_from_directory
import razorpay

APP_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(APP_DIR)
DB_PATH = os.environ.get("ARUN_WIFI_DB", os.path.join(APP_DIR, "arun_wifi.sqlite3"))
KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "")
KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")
WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
PAYMENTS_ENABLED = os.environ.get("ARUN_WIFI_PAYMENTS_ENABLED", "false").lower() == "true"
CURRENCY = "INR"

PACKAGES = {
    "day": {"amount": 1000, "days": 1, "label": "১ দিন"},
    "20": {"amount": 10000, "days": 20, "label": "২০ দিন"},
    "30": {"amount": 15000, "days": 30, "label": "৩০ দিন"},
}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS orders (
            order_id TEXT PRIMARY KEY, phone TEXT NOT NULL, package_id TEXT NOT NULL,
            amount INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'created',
            payment_id TEXT, created_at TEXT NOT NULL, paid_at TEXT,
            expires_at TEXT, access_status TEXT NOT NULL DEFAULT 'pending',
            raw_payment TEXT
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS webhook_events (
            event_id TEXT PRIMARY KEY, received_at TEXT NOT NULL
        )""")


def razorpay_client():
    if not KEY_ID or not KEY_SECRET:
        raise RuntimeError("Razorpay keys are not configured on the server")
    return razorpay.Client(auth=(KEY_ID, KEY_SECRET))


def json_error(message, status=400):
    return jsonify({"ok": False, "error": message}), status


@app.get("/")
def home():
    return send_from_directory(PROJECT_DIR, "index.html")


@app.get("/api/health")
def health():
    return jsonify({"ok": True, "service": "ARUN WiFi API"})


@app.get("/api/config")
def public_config():
    return jsonify({
        "key_id": KEY_ID if PAYMENTS_ENABLED else "",
        "payments_enabled": PAYMENTS_ENABLED,
        "currency": CURRENCY,
        "packages": {
            key: {"amount": value["amount"], "days": value["days"], "label": value["label"]}
            for key, value in PACKAGES.items()
        }
    })


@app.post("/api/create-order")
def create_order():
    if not PAYMENTS_ENABLED:
        return json_error("পেমেন্ট ব্যবস্থা এখনো পরীক্ষাধীন; এখন পেমেন্ট নেওয়া হচ্ছে না।", 503)
    data = request.get_json(silent=True) or {}
    phone = str(data.get("phone", "")).strip()
    package_id = str(data.get("package_id", "")).strip()
    if len(phone) != 10 or not phone.isdigit() or phone[0] not in "6789":
        return json_error("সঠিক ১০ সংখ্যার ভারতীয় মোবাইল নম্বর দিন।")
    package = PACKAGES.get(package_id)
    if not package:
        return json_error("প্যাকেজটি সঠিক নয়।")
    try:
        client = razorpay_client()
        receipt = "arun" + datetime.now(timezone.utc).strftime("%y%m%d%H%M%S%f")
        order = client.order.create(data={
            "amount": package["amount"],
            "currency": CURRENCY,
            "receipt": receipt,
            "notes": {"phone": phone, "package_id": package_id, "service": "ARUN WiFi"}
        })
        with db() as conn:
            conn.execute("""INSERT INTO orders
                (order_id, phone, package_id, amount, status, created_at)
                VALUES (?, ?, ?, ?, 'created', ?)""",
                (order["id"], phone, package_id, package["amount"],
                 datetime.now(timezone.utc).isoformat()))
        return jsonify({
            "ok": True, "order_id": order["id"], "amount": package["amount"],
            "currency": CURRENCY, "key_id": KEY_ID,
            "customer": {"name": "ARUN WiFi Customer", "contact": phone}
        })
    except Exception:
        app.logger.exception("Could not create Razorpay order")
        return json_error("এখন অর্ডার তৈরি করা যাচ্ছে না। পরে আবার চেষ্টা করুন।", 503)


@app.post("/api/verify-payment")
def verify_payment():
    data = request.get_json(silent=True) or {}
    order_id = str(data.get("razorpay_order_id", ""))
    payment_id = str(data.get("razorpay_payment_id", ""))
    signature = str(data.get("razorpay_signature", ""))
    if not all((order_id, payment_id, signature)):
        return json_error("পেমেন্ট যাচাইয়ের তথ্য অসম্পূর্ণ।")
    try:
        client = razorpay_client()
        client.utility.verify_payment_signature({
            "razorpay_order_id": order_id,
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature
        })
        payment = client.payment.fetch(payment_id)
        if payment.get("order_id") != order_id or payment.get("status") != "captured":
            return json_error("পেমেন্ট এখনো নিশ্চিত হয়নি।", 409)
        activate_paid_order(order_id, payment_id, payment)
        return jsonify({"ok": True, "message": "পেমেন্ট যাচাই হয়েছে।", "access_status": "pending_router"})
    except Exception:
        app.logger.exception("Payment verification failed")
        return json_error("পেমেন্ট যাচাই করা যায়নি।", 400)


def activate_paid_order(order_id, payment_id, payment):
    with db() as conn:
        row = conn.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
        if not row:
            raise ValueError("Unknown order")
        if int(payment.get("amount", -1)) != row["amount"] or payment.get("currency") != CURRENCY:
            raise ValueError("Payment amount/currency mismatch")
        if row["status"] == "paid":
            return
        package = PACKAGES[row["package_id"]]
        now = datetime.now(timezone.utc)
        start = now
        # Extend an existing active package rather than discarding remaining time.
        previous = conn.execute(
            "SELECT expires_at FROM orders WHERE phone=? AND status='paid' AND expires_at>?",
            (row["phone"], now.isoformat())
        ).fetchall()
        if previous:
            latest = max(datetime.fromisoformat(item["expires_at"]) for item in previous)
            start = max(now, latest)
        expiry = start + timedelta(days=package["days"])
        conn.execute("""UPDATE orders SET status='paid', payment_id=?, paid_at=?,
            expires_at=?, raw_payment=? WHERE order_id=?""",
            (payment_id, now.isoformat(), expiry.isoformat(),
             json.dumps(payment), order_id))


@app.post("/api/webhook/razorpay")
def razorpay_webhook():
    if not WEBHOOK_SECRET:
        return json_error("Webhook is not configured", 503)
    body = request.get_data()
    supplied = request.headers.get("X-Razorpay-Signature", "")
    expected = hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, supplied):
        return json_error("Invalid webhook signature", 400)
    event = request.get_json(silent=True) or {}
    event_id = request.headers.get("X-Razorpay-Event-Id", "")
    if not event_id:
        return json_error("Missing event ID", 400)
    with db() as conn:
        exists = conn.execute("SELECT 1 FROM webhook_events WHERE event_id=?", (event_id,)).fetchone()
        if exists:
            return jsonify({"ok": True, "duplicate": True})
    if event.get("event") in ("payment.captured", "order.paid"):
        entity = (event.get("payload", {}).get("payment", {}).get("entity")
                  or event.get("payload", {}).get("order", {}).get("entity") or {})
        order_id = entity.get("order_id") or entity.get("id")
        payment_id = entity.get("id") if entity.get("entity") == "payment" else None
        if order_id and payment_id:
            try:
                payment = razorpay_client().payment.fetch(payment_id)
                if payment.get("status") == "captured":
                    activate_paid_order(order_id, payment_id, payment)
            except Exception:
                app.logger.exception("Webhook payment processing failed")
                return json_error("Webhook processing failed; provider will retry", 500)
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO webhook_events VALUES (?, ?)",
                     (event_id, datetime.now(timezone.utc).isoformat()))
    return jsonify({"ok": True})


@app.get("/api/payment-status/<order_id>")
def payment_status(order_id):
    with db() as conn:
        row = conn.execute(
            "SELECT status, access_status, expires_at FROM orders WHERE order_id=?",
            (order_id,)
        ).fetchone()
    if not row:
        return json_error("অর্ডার পাওয়া যায়নি।", 404)
    return jsonify({"ok": True, "status": row["status"],
                    "access_status": row["access_status"], "expires_at": row["expires_at"]})


init_db()
