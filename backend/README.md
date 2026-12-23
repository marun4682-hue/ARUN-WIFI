# ARUN WiFi backend

Flask API groundwork for the ARUN WiFi recharge portal.

## Included
- Server-side Razorpay order creation (amounts are fixed on the server).
- Checkout signature verification and server-side captured-payment check.
- Razorpay webhook HMAC verification and event de-duplication.
- SQLite order ledger and package expiry calculation.
- Packages: ₹10/1 day, ₹100/20 days, ₹150/30 days.

## Not live yet
This code is not deployed and does not yet grant router access. Do not accept customer payments until the backend is deployed, Razorpay live credentials/webhook are configured, end-to-end tests pass, and the router access adapter is implemented and tested.

## Environment
Set these server-side environment variables (never in browser JavaScript or Git):
- RAZORPAY_KEY_ID
- RAZORPAY_KEY_SECRET
- RAZORPAY_WEBHOOK_SECRET
- ARUN_WIFI_DB (optional persistent SQLite path)
- ARUN_WIFI_PAYMENTS_ENABLED (defaults to false; keep false until router integration and end-to-end tests are complete)

Install with `pip install -r requirements.txt`, then run locally with:
```sh
flask --app app run
```

## API
- GET /api/health
- GET /api/config
- POST /api/create-order with JSON: {"phone":"9876543210","package_id":"day"}
- POST /api/verify-payment with Razorpay checkout response fields
- POST /api/webhook/razorpay (configure this exact endpoint in Razorpay)
- GET /api/payment-status/<order_id>

## Important router integration work still required
The TP-Link TL-R470T+ v6 is the captive-portal gateway in this project. The router access adapter and expiry enforcement must be implemented only after confirming the exact supported authentication method and deployment environment. The current API deliberately reports access as pending; it must never claim a customer has internet access before the router confirms it.

## Deployment
The project previously referenced PythonAnywhere, but deployment has not been performed. Confirm the actual hosting account and its available plan/features before deployment. No paid hosting or recurring service should be enabled without the owner's explicit approval.

## Automated checks
Run the safety and package-rule tests from the repository root:
```sh
python -m unittest discover -s backend/tests -v
```
These tests cover the health/config endpoints, the default payment-off switch, input validation, and server-controlled package prices. They do not simulate a real Razorpay payment or router activation.
