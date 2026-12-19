import base64
import hashlib
import json

import pytest

from aoscs.access import AccessError, AccessVerifier

# Throwaway RSA keys made for these tests only (openssl genrsa). They protect nothing.
N2048 = 22022125069545113198881931731957055495028469295167614594970359107490862402199655124205782485649433999528759755448316113604934140552587368975624589425273306076755329629091880272402166464294433035380488876216229827233316282624872603076241733232274794206669381029779264052205371075053087359283497922167333823342746614440332654218523894320563243896121260838754083609704808795403103102712024354169189848812575997830827519695449955934897059909108103833746426417798074787909278915672302028195833552709095618968387548088538963674944413468536184005086192728175953076937570939994045860763242314757823658668062110652616543095537
D2048 = 2573621861050185726997523767262143339433038532915586007642674831076682105351895243851444040123731861427754870790220075897587478561610489631571611920108766822434183280119851549602944793781086449150543422844196472935593167350106035780718303169598740388313178651861992208612553779755429697495343250162192498176294476433075369074452766354972348393783818537217409158394887353900803267286768823424435114084164596612069364230582464272327127477674266283671402194801012919044048810648266867077250763995803759979946310219522182080088600244711061964918955152012824686701999928801956166401542571400160245275481252537168375247613
N1024 = 115894227011617222039112495839419671759569311958962574270723218330644895703155876099246437617238265509095250789464739184539394550691035218216282660737098664535403667272635677748434393198626945178018372934212087766792362544629987796069272134158574073639089429925556738572006282428703725386592985085662958954199
D1024 = 45977843085616487984145214029096715836074310861544271648668747068019092852618410647121585944553380582517913858218765259289016255214106774396498911747021754384947716852857549643170402277799710314457698318205623887842328411324851073333330197062626914353623323936695594277644730837760293933033551868818402201473
E = 65537
TEAM, AUD = "lorem.cloudflareaccess.com", "aud-tag-1234"
PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
NOW = 1_800_000_000


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def b64n(n: int) -> str:
    return b64(n.to_bytes((n.bit_length() + 7) // 8, "big"))


def sign(header: dict, claims: dict, n=N2048, d=D2048) -> str:
    signing = f"{b64(json.dumps(header).encode())}.{b64(json.dumps(claims).encode())}"
    k = (n.bit_length() + 7) // 8
    t = PREFIX + hashlib.sha256(signing.encode()).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return signing + "." + b64(pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big"))


def claims(**over):
    c = {"iss": f"https://{TEAM}", "aud": [AUD], "exp": NOW + 600, "iat": NOW - 10, "nbf": NOW - 10,
         "email": "lorem@example.com"}
    c.update(over)
    return {k: v for k, v in c.items() if v is not None}


HEADER = {"alg": "RS256", "kid": "k1", "typ": "JWT"}


def jwks(*keys):
    return {"keys": [{"kty": "RSA", "kid": kid, "n": b64n(n), "e": b64n(E), "alg": "RS256"} for kid, n in keys]}


def verifier(*responses, calls=None, clock=lambda: NOW):
    seq = list(responses)

    def get_json(url):
        if calls is not None:
            calls.append(url)
        r = seq.pop(0) if len(seq) > 1 else seq[0]
        if isinstance(r, Exception):
            raise r
        return r
    return AccessVerifier(TEAM, AUD, get_json=get_json, clock=clock)


def test_valid_token_returns_claims():
    calls = []
    v = verifier(jwks(("k1", N2048)), calls=calls)
    assert v.verify(sign(HEADER, claims()))["email"] == "lorem@example.com"
    assert calls == [f"https://{TEAM}/cdn-cgi/access/certs"]


def test_rejects_tampered_payload():
    t = sign(HEADER, claims())
    h, p, s = t.split(".")
    forged = b64(json.dumps(claims(email="evil@example.com")).encode())
    with pytest.raises(AccessError):
        verifier(jwks(("k1", N2048))).verify(f"{h}.{forged}.{s}")


def test_rejects_wrong_alg():
    v = verifier(jwks(("k1", N2048)))
    good = sign(HEADER, claims())
    _, p, s = good.split(".")
    for header in ({"alg": "none", "kid": "k1"}, {"alg": "HS256", "kid": "k1"}, {"kid": "k1"}, {"alg": "RS256"}):
        with pytest.raises(AccessError):
            v.verify(f"{b64(json.dumps(header).encode())}.{p}.{s}")
    import hmac
    hs_header = b64(json.dumps({"alg": "HS256", "kid": "k1"}).encode())
    mac = hmac.new(b64n(N2048).encode(), f"{hs_header}.{p}".encode(), hashlib.sha256).digest()
    with pytest.raises(AccessError):
        v.verify(f"{hs_header}.{p}.{b64(mac)}")


@pytest.mark.parametrize("over", [
    {"iss": "https://evil.cloudflareaccess.com"},
    {"aud": ["other"]},
    {"aud": "other"},
    {"exp": NOW - 61},
    {"nbf": NOW + 61},
    {"iat": NOW + 61},
    {"exp": None},
    {"email": None},
])
def test_rejects_wrong_iss_aud_and_times(over):
    with pytest.raises(AccessError):
        verifier(jwks(("k1", N2048))).verify(sign(HEADER, claims(**over)))


def test_leeway_and_string_aud_pass():
    v = verifier(jwks(("k1", N2048)))
    assert v.verify(sign(HEADER, claims(exp=NOW - 30, nbf=NOW + 30, aud=AUD)))


@pytest.mark.parametrize("token", [None, "", "a.b", "a.b.c.d", "!!.??.**", f"{b64(b'not json')}.e30.AA"])
def test_rejects_missing_or_garbled_token(token):
    with pytest.raises(AccessError):
        verifier(jwks(("k1", N2048))).verify(token)


def test_unknown_kid_refetches_once():
    calls = []
    t = {"now": NOW}
    v = verifier(jwks(("old", N2048)), jwks(("old", N2048), ("k1", N2048)), calls=calls, clock=lambda: t["now"])
    v.verify(sign({"alg": "RS256", "kid": "old"}, claims()))
    assert v.verify(sign(HEADER, claims()))
    assert len(calls) == 2
    with pytest.raises(AccessError):
        v.verify(sign({"alg": "RS256", "kid": "k9"}, claims()))
    with pytest.raises(AccessError):
        v.verify(sign({"alg": "RS256", "kid": "k8"}, claims()))
    assert len(calls) == 2        # k1's refetch used the slot; k9 and k8 within 5 minutes don't refetch
    t["now"] += 301
    with pytest.raises(AccessError):
        v.verify(sign({"alg": "RS256", "kid": "k8"}, claims(exp=NOW + 900)))
    assert len(calls) == 3


def test_jwks_unreachable_rejects_and_retries_slowly():
    calls = []
    t = {"now": NOW}
    v = verifier(OSError("down"), calls=calls, clock=lambda: t["now"])
    for _ in range(3):
        with pytest.raises(AccessError):
            v.verify(sign(HEADER, claims()))
    assert len(calls) == 1
    t["now"] += 11
    with pytest.raises(AccessError):
        v.verify(sign(HEADER, claims()))
    assert len(calls) == 2


def test_short_key_rejected():
    with pytest.raises(AccessError):
        verifier(jwks(("k1", N1024))).verify(sign(HEADER, claims(), n=N1024, d=D1024))


def test_signature_wrong_length_rejected():
    h, p, s = sign(HEADER, claims()).split(".")
    sig = base64.urlsafe_b64decode(s + "==")
    for bad in (sig[1:], b"\x00" + sig):
        with pytest.raises(AccessError):
            verifier(jwks(("k1", N2048))).verify(f"{h}.{p}.{b64(bad)}")


def test_odd_exponent_rejected():
    keys = jwks(("k1", N2048))
    keys["keys"][0]["e"] = b64n(3)
    with pytest.raises(AccessError):
        verifier(keys).verify(sign(HEADER, claims()))


@pytest.mark.parametrize("team", ["evil.com/x", "https://lorem.cloudflareaccess.com", "a b", ""])
def test_team_domain_must_be_a_hostname(team):
    with pytest.raises(ValueError):
        AccessVerifier(team, AUD)


def test_from_env(monkeypatch):
    monkeypatch.delenv("ACCESS_TEAM_DOMAIN", raising=False)
    monkeypatch.delenv("ACCESS_AUD", raising=False)
    assert AccessVerifier.from_env() is None
    monkeypatch.setenv("ACCESS_TEAM_DOMAIN", TEAM)
    assert AccessVerifier.from_env() is None
    monkeypatch.setenv("ACCESS_AUD", AUD)
    assert isinstance(AccessVerifier.from_env(), AccessVerifier)


def test_keys_refresh_hourly_and_rotation_is_not_starved():
    calls = []
    t = {"now": NOW}
    v = verifier(jwks(("k1", N2048)), calls=calls, clock=lambda: t["now"])
    v.verify(sign(HEADER, claims()))
    t["now"] += 3601
    v.verify(sign(HEADER, claims(exp=NOW + 4000, iat=NOW + 3590, nbf=NOW + 3590)))
    assert len(calls) == 2           # the hourly refresh
    t["now"] += 61
    with pytest.raises(AccessError):
        v.verify(sign({"alg": "RS256", "kid": "zz"}, claims(exp=NOW + 9000)))
    assert len(calls) == 3           # unknown kid after 60 s may refetch


def test_key_fetch_names_the_app(monkeypatch):
    import io
    import aoscs.access as acc
    seen = {}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=None):
        seen["ua"] = req.get_header("User-agent")
        return Resp(b'{"keys": []}')
    monkeypatch.setattr(acc.urllib.request, "urlopen", urlopen)
    acc._get_json("https://lorem.cloudflareaccess.com/cdn-cgi/access/certs")
    assert seen["ua"].startswith("aos-cheatsheet/")
