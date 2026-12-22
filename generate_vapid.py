"""Jednorazowy generator kluczy VAPID dla powiadomien Web Push w aplikacji PWA."""
import base64
from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid01


def main():
    vapid = Vapid01()
    vapid.generate_keys()
    raw_pub = vapid.public_key.public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    pub_b64 = base64.urlsafe_b64encode(raw_pub).rstrip(b"=").decode("ascii")
    priv_pem = vapid.private_pem().decode("utf-8").strip()

    print("=== VAPID PUBLIC KEY (wklej do docs/app.js -> VAPID_PUBLIC_KEY) ===")
    print(pub_b64)
    print()
    print("=== VAPID PRIVATE KEY PEM (wklej do GitHub Secret: VAPID_PRIVATE_KEY) ===")
    print(priv_pem)


if __name__ == "__main__":
    main()
