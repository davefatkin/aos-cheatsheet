"""Check the Cloudflare Access token on each request.

A firewall that only lets Cloudflare in isn't enough: anyone can put their own Cloudflare site in front
of the same server and arrive from Cloudflare's addresses without passing the Access login. Access signs
a token (Cf-Access-Jwt-Assertion) for every request it lets through; this checks it with RS256 against
the team's published keys, using only the standard library.
"""
from __future__ import annotations

from aoscs import USER_AGENT

import base64
import hashlib
import hmac
import json
import os
import re
import threading
import time
import urllib.request

ALG = "RS256"
MIN_BITS = 2048
REFETCH_S = 60       # an unknown key id refetches the keys at most this often
REFRESH_S = 3600     # and the keys are refreshed this often anyway, so a removed key stops being trusted
EMPTY_RETRY_S = 10   # with no keys at all (start-up, or Cloudflare unreachable), retry at most this often
TIMEOUT = 10
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")   # DigestInfo for SHA-256
_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}\.)+[A-Za-z]{2,63}$")


class AccessError(Exception):
    pass


def _b64(part: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]*", part):
        raise AccessError("token part isn't base64url")
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def _json(part: str) -> dict:
    try:
        value = json.loads(_b64(part))
    except (ValueError, UnicodeDecodeError) as e:
        raise AccessError(f"token part isn't JSON ({type(e).__name__})") from None
    if not isinstance(value, dict):
        raise AccessError("token part isn't a JSON object")
    return value


def _int(part: str) -> int:
    return int.from_bytes(_b64(part), "big")


def _get_json(url: str):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=TIMEOUT) as r:
        return json.loads(r.read())


class AccessVerifier:
    def __init__(self, team_domain: str, audience: str, *, get_json=None, clock=time.time, leeway_s: int = 60):
        if not _HOST.match(team_domain or ""):
            raise ValueError("ACCESS_TEAM_DOMAIN must be a hostname like yourteam.cloudflareaccess.com")
        if not audience:
            raise ValueError("ACCESS_AUD must be set")
        self.issuer = f"https://{team_domain}"
        self.certs_url = f"https://{team_domain}/cdn-cgi/access/certs"
        self.audience = audience
        self._get_json, self._clock, self._leeway = get_json or _get_json, clock, leeway_s
        self._keys: dict[str, tuple[int, int]] = {}
        self._fetched_at = self._unknown_at = float("-inf")
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls) -> "AccessVerifier | None":
        team, aud = os.environ.get("ACCESS_TEAM_DOMAIN"), os.environ.get("ACCESS_AUD")
        return cls(team, aud) if team and aud else None

    def _fetch(self) -> dict[str, tuple[int, int]]:
        """The team's RSA keys by kid; empty if they couldn't be fetched. Runs outside the lock."""
        try:
            data = self._get_json(self.certs_url)
        except Exception:
            return {}
        keys = {}
        for k in data.get("keys", []) if isinstance(data, dict) else []:
            try:
                if k.get("kty") == "RSA" and k.get("kid"):
                    keys[k["kid"]] = (_int(k["n"]), _int(k["e"]))
            except (AccessError, KeyError, TypeError, ValueError):
                continue
        return keys

    def _key(self, kid: str) -> tuple[int, int]:
        with self._lock:
            now = self._clock()
            if not self._keys:
                due = now - self._fetched_at >= EMPTY_RETRY_S
            else:
                due = now - self._fetched_at >= REFRESH_S or (
                    kid not in self._keys and now - self._unknown_at >= REFETCH_S)
                if kid not in self._keys and due:
                    self._unknown_at = now
            if due:
                self._fetched_at = now
        if due:
            keys = self._fetch()
            if keys:
                with self._lock:
                    self._keys = keys       # swap in the whole set: a key Cloudflare removed is dropped
        with self._lock:
            if kid not in self._keys:
                raise AccessError("unknown signing key")
            return self._keys[kid]

    def verify(self, token: str | None) -> dict:
        if not token or not isinstance(token, str) or token.count(".") != 2:
            raise AccessError("no token, or not a JWT")
        h, p, s = token.split(".")
        header = _json(h)
        if header.get("alg") != ALG or not isinstance(header.get("kid"), str):
            raise AccessError("token isn't RS256 with a key id")
        n, e = self._key(header["kid"])
        if n.bit_length() < MIN_BITS or e != 65537:
            raise AccessError("signing key is too weak")
        k = (n.bit_length() + 7) // 8
        sig = _b64(s)
        if len(sig) != k:
            raise AccessError("signature has the wrong length")
        sig_int = int.from_bytes(sig, "big")
        if sig_int >= n:
            raise AccessError("signature out of range")
        digest = SHA256_PREFIX + hashlib.sha256(f"{h}.{p}".encode("ascii")).digest()
        expected = b"\x00\x01" + b"\xff" * (k - len(digest) - 3) + b"\x00" + digest
        if not hmac.compare_digest(pow(sig_int, e, n).to_bytes(k, "big"), expected):
            raise AccessError("bad signature")
        claims = _json(p)
        now = self._clock()
        aud = claims.get("aud")
        if claims.get("iss") != self.issuer:
            raise AccessError("wrong issuer")
        if not (aud == self.audience or (isinstance(aud, list) and self.audience in aud)):
            raise AccessError("wrong audience")
        exp = claims.get("exp")
        if not isinstance(exp, (int, float)) or exp + self._leeway < now:
            raise AccessError("token expired")
        for field in ("nbf", "iat"):
            v = claims.get(field)
            if v is not None and (not isinstance(v, (int, float)) or v - self._leeway > now):
                raise AccessError(f"token {field} is in the future")
        if not isinstance(claims.get("email"), str) or not claims["email"]:
            raise AccessError("token has no email")
        return claims
