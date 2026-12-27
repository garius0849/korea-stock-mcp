"""저평가 주식찾기 회원 기능: 회원 코드 로그인, 관심 종목 저장, 공시·CB 변동·CB 전환가 알림

web_api.py가 불러서 주소를 붙인다. 이름·이메일·전화번호는 받지 않는다.
버튼 한 번으로 가입하면 16자리 회원 코드를 주고, 다른 기기에서는 그 코드로 로그인한다. 저장하는 것은
회원 코드의 해시(되돌릴 수 없는 값), 관심 종목, 알림 받을 기기 주소, 보낸 알림 기록뿐이고 탈퇴하면 모두 지운다.

환경변수
  DATABASE_URL   Postgres 연결 주소(필수). 없으면 회원 기능만 '준비 중'이 되고 나머지 서버는 그대로 돈다.
  SITE_ORIGIN    (선택) 사이트 주소. 기본 https://garius0849.github.io
  MEMBER_MAX     (선택) 받을 수 있는 회원 수. 기본 300

주소
  GET  /api/member/config        준비 여부와 알림 공개키
  POST /api/member/signup        → 로그인 토큰과 회원 코드
  POST /api/member/login         {"code"} → 로그인 토큰
  GET  /api/member/me            내 관심 종목·알림 기록·설정
  POST /api/member/watch         {"code", "on"}
  POST /api/member/settings      {"want": "all"|"cb"} 또는 {"touch": true|false}(CB 전환가 알림)
  POST /api/member/push          {"sub": 기기 알림 주소} / {"off": 주소}
  POST /api/member/test          시험 알림
  POST /api/member/logout, /api/member/delete
  GET  /api/quotes?codes=a,b     관심 종목 시세
  POST /api/alerts/run           새 공시와 CB 전환가에 닿은 주가를 확인해 알림을 보냄. GitHub Actions가 30분마다 부른다.
                                 누가 불러도 5분에 한 번만 돌고 개수만 돌려주므로 비밀번호가 없다.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import struct
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

KST = timezone(timedelta(hours=9))
ORIGIN = os.environ.get("SITE_ORIGIN", "https://garius0849.github.io").rstrip("/")
SITE = ORIGIN + "/korea-stock-mcp/"
MEMBER_MAX = int(os.environ.get("MEMBER_MAX") or 300)
WATCH_MAX = 30
SESSION_DAYS = 180
RUN_GAP = 300  # 초. 알림 확인은 이 간격보다 자주 돌지 않는다


class Bad(Exception):
    """화면에 그대로 보여 줄 문장."""

    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


def db_url():
    # Neon 화면에서 "psql 'postgresql://…'"처럼 앞말까지 복사해도 주소만 골라 쓴다
    m = re.search(r"postgres(?:ql)?://[^\s'\"]+", os.environ.get("DATABASE_URL", ""))
    return m.group(0) if m else None


def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64(s):
    s = str(s)
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# ------------------------------------------------------------ 저장소

# member.uid = 회원 코드의 해시, member.touch = CB 전환가 알림을 받을지
# cb_touch = 회차마다 주가가 전환가 위에 있는지(up). 종목 자료일 뿐 누가 담았는지는 들어 있지 않다
SCHEMA = """
create table if not exists member(
  id bigserial primary key, uid bytea unique not null, want text not null default 'all',
  created timestamptz not null default now(), seen timestamptz not null default now());
create table if not exists session(
  hash bytea primary key, member_id bigint not null references member on delete cascade, expires timestamptz not null);
create table if not exists watch(
  member_id bigint not null references member on delete cascade, code text not null, corp text not null,
  name text not null, added timestamptz not null default now(), primary key(member_id, code));
create table if not exists push(
  endpoint text primary key, member_id bigint not null references member on delete cascade,
  p256dh text not null, auth text not null, created timestamptz not null default now());
create table if not exists alert(
  id bigserial primary key, member_id bigint not null references member on delete cascade, key text not null,
  code text not null, name text not null, title text not null, body text not null default '', url text not null default '',
  created timestamptz not null default now(), unique(member_id, key));
create table if not exists filing_seen(rcept_no text primary key, at timestamptz not null default now());
create table if not exists cb_snap(code text primary key, rows jsonb not null, at timestamptz not null default now());
create table if not exists meta(k text primary key, v text not null, at timestamptz not null default now());
alter table member add column if not exists touch boolean not null default true;
create table if not exists cb_touch(
  code text not null, no text not null, conv double precision not null, up boolean not null,
  px double precision not null, day text not null, primary key(code, no));
"""
_schema_done, _schema_lock = False, threading.Lock()


def connect():
    global _schema_done
    import psycopg  # 무료 서버 메모리를 아끼려고 회원 기능을 쓸 때만 읽는다
    url = db_url()
    if not url:
        raise Bad("회원 기능을 준비하고 있어요.", 503)
    con = psycopg.connect(url, connect_timeout=20, prepare_threshold=None)
    if not _schema_done:
        with _schema_lock:
            if not _schema_done:
                try:
                    con.execute(SCHEMA)
                    con.commit()
                except BaseException:
                    con.close()
                    raise
                _schema_done = True
    return con


def _meta(con, k):
    r = con.execute("select v from meta where k=%s", (k,)).fetchone()
    return r[0] if r else None


def _set_meta(con, k, v):
    con.execute("insert into meta(k,v) values(%s,%s) on conflict(k) do update set v=excluded.v, at=now()", (k, v))


# ------------------------------------------------------------ 아이폰 알림(웹 푸시)

PUSH_HOSTS = ("web.push.apple.com", "fcm.googleapis.com", "push.services.mozilla.com", "notify.windows.com")


def push_ok(endpoint):
    """알림 회사 주소만 받는다(서버가 엉뚱한 주소를 부르지 않게)."""
    u = urlsplit(str(endpoint))
    host = u.hostname or ""
    try:
        port = u.port
    except ValueError:
        return False
    return (u.scheme == "https" and port in (None, 443) and not u.username and len(endpoint) < 1000
            and any(host == h or host.endswith("." + h) for h in PUSH_HOSTS))


def vapid(con):
    """알림 서명 열쇠. 처음 한 번 만들어 저장소에 넣고 계속 쓴다. (비밀키, 공개키 base64url)"""
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import ec
    v = _meta(con, "vapid")
    if not v:
        n = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
        con.execute("insert into meta(k,v) values('vapid',%s) on conflict do nothing", (b64(n.to_bytes(32, "big")),))
        con.commit()
        v = _meta(con, "vapid")
    key = ec.derive_private_key(int.from_bytes(unb64(v), "big"), ec.SECP256R1())
    pub = key.public_key().public_bytes(ser.Encoding.X962, ser.PublicFormat.UncompressedPoint)
    return key, b64(pub)


def _jwt(key, endpoint):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    u = urlsplit(endpoint)
    head = b64(b'{"typ":"JWT","alg":"ES256"}')
    body = b64(json.dumps({"aud": f"https://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": SITE}).encode())
    r, s = decode_dss_signature(key.sign(f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256())))
    return f"{head}.{body}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def encrypt(data, p256dh, auth, _key=None, _salt=None):
    """웹 푸시 본문 암호화 (RFC 8291 aes128gcm). 받는 기기만 풀 수 있다."""
    from cryptography.hazmat.primitives import hashes, serialization as ser
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    ua = unb64(p256dh)
    mine = _key or ec.generate_private_key(ec.SECP256R1())
    pub = mine.public_key().public_bytes(ser.Encoding.X962, ser.PublicFormat.UncompressedPoint)
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua))
    kdf = lambda n, salt, info, ikm: HKDF(hashes.SHA256(), n, salt, info).derive(ikm)
    ikm = kdf(32, unb64(auth), b"WebPush: info\0" + ua + pub, shared)
    salt = _salt or secrets.token_bytes(16)
    cek = kdf(16, salt, b"Content-Encoding: aes128gcm\0", ikm)
    nonce = kdf(12, salt, b"Content-Encoding: nonce\0", ikm)
    return salt + struct.pack("!IB", 4096, len(pub)) + pub + AESGCM(cek).encrypt(nonce, data + b"\x02", None)


def _post(url, content, headers):
    import httpx
    return httpx.post(url, content=content, headers=headers, timeout=15, follow_redirects=False).status_code


def send_push(con, member_id, title, body, url="member.html", tag=None):
    """회원의 모든 기기로 보낸다. 보낸 기기 수를 돌려주고, 없어진 기기는 지운다."""
    key, pub = vapid(con)
    data = json.dumps({"title": title[:120], "body": body[:600], "url": url, "tag": tag}, ensure_ascii=False).encode()
    sent = 0
    for ep, p, a in con.execute("select endpoint,p256dh,auth from push where member_id=%s", (member_id,)).fetchall():
        try:
            code = _post(ep, encrypt(data, p, a), {
                "Authorization": f"vapid t={_jwt(key, ep)}, k={pub}", "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream", "TTL": "86400", "Urgency": "high"})
        except Exception as ex:
            print("push failed:", type(ex).__name__)
            continue
        if code in (404, 410):
            con.execute("delete from push where endpoint=%s", (ep,))
        elif 200 <= code < 300:
            sent += 1
        else:
            print("push status:", code)
    con.commit()
    return sent


# ------------------------------------------------------------ 가입·로그인(회원 코드)

LETTERS = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # 헷갈리는 0·O·1·I·L은 뺀다
_SIGN, _sign_lock = {}, threading.Lock()  # 접속 주소 해시 → 가입한 시각들 (메모리에만 둔다)


def clean_code(v):
    return re.sub(r"[^0-9A-Z]", "", str(v or "").upper())


def _login(con, mid):
    token = secrets.token_urlsafe(32)
    con.execute("insert into session(hash,member_id,expires) values(%s,%s,now()+make_interval(days=>%s))",
                (_hash(token), mid, SESSION_DAYS))
    con.execute("delete from session where expires<now()")
    con.commit()
    return token


def client_ip(request):
    """접속 횟수를 셀 때 쓰는 주소. Render 앞단(Cloudflare)이 적는 CF-Connecting-IP를 먼저 본다.
    x-forwarded-for의 맨 앞은 보내는 사람이 아무 값이나 적어 횟수 제한을 피할 수 있어서, 앞의 것이 없을 때만 쓴다."""
    h = request.headers
    return (h.get("cf-connecting-ip") or (h.get("x-forwarded-for") or "").split(",")[0]).strip() or \
        (request.client.host if request.client else "?")


def signup(who_ip=""):
    k, now = _hash("ip" + who_ip), time.time()
    with _sign_lock:  # 한 곳에서 장난으로 자리를 다 채우지 못하게 한 시간에 5번까지
        for x in [x for x, v in _SIGN.items() if v[-1] < now - 3600]:
            _SIGN.pop(x)
        times = [t for t in _SIGN.get(k, []) if t > now - 3600]
        if len(times) >= 5:
            raise Bad("잠시 뒤에 다시 시작해 주세요.", 429)
        _SIGN[k] = times + [now]
    code = "".join(secrets.choice(LETTERS) for _ in range(16))
    with connect() as con:
        # 가입만 하고 아무것도 담지 않은 채 일주일 넘게 안 온 빈 자리는 비운다
        con.execute("""delete from member m where seen<now()-interval '7 days' and not exists(select 1 from watch where member_id=m.id)
                       and not exists(select 1 from push where member_id=m.id)""")
        if con.execute("select count(*) from member").fetchone()[0] >= MEMBER_MAX:
            raise Bad("지금은 새 회원을 더 받지 않아요.", 403)
        mid = con.execute("insert into member(uid) values(%s) returning id", (_hash(code),)).fetchone()[0]
        return {"token": _login(con, mid), "code": "-".join(code[i:i + 4] for i in range(0, 16, 4))}


def login(code):
    code = clean_code(code)
    if len(code) != 16:
        raise Bad("회원 코드 16자리를 모두 넣어 주세요.")
    with connect() as con:
        r = con.execute("select id from member where uid=%s", (_hash(code),)).fetchone()
        if not r:
            raise Bad("그 코드로 가입한 회원이 없어요. 글자를 다시 확인해 주세요.", 404)
        return {"token": _login(con, r[0])}


def _hash(token):
    return hashlib.sha256(token.encode()).digest()


def who(con, token):
    r = con.execute("""update session set expires=now()+make_interval(days=>%s) where hash=%s and expires>now()
                       returning member_id""", (SESSION_DAYS, _hash(token or ""))).fetchone()
    if not r:
        raise Bad("로그인이 필요해요.", 401)
    con.execute("update member set seen=now() where id=%s", (r[0],))
    return r[0]


# ------------------------------------------------------------ 내 정보

def _t(v):
    return v.astimezone(KST).strftime("%Y-%m-%d %H:%M") if v else None


def me(con, mid):
    want, touch, since = con.execute("select want,touch,created from member where id=%s", (mid,)).fetchone()
    snaps, today = {}, datetime.now(KST).date()
    watch = con.execute("""select w.code,w.name,w.added,s.rows from watch w left join cb_snap s using(code)
                           where member_id=%s order by w.added desc""", (mid,)).fetchall()
    for code, _, _, rows in watch:
        snaps[code] = [{"no": r["no"], "left": r["left"], "price": r["price"], "from": r["from"],
                        "live": live(r, today)} for r in rows or []]
    last = con.execute("select at from meta where k='ok'").fetchone()
    return {
        "since": _t(since), "want": want, "touch": touch, "max": WATCH_MAX,
        "watch": [{"code": c, "name": n, "added": _t(a), "cb": snaps[c]} for c, n, a, _ in watch],
        "push": con.execute("select count(*) from push where member_id=%s", (mid,)).fetchone()[0],
        "alerts": [{"code": c, "name": n, "title": t, "body": b, "url": u, "at": _t(a)} for c, n, t, b, u, a in con.execute(
            "select code,name,title,body,url,created from alert where member_id=%s order by id desc limit 50", (mid,)).fetchall()],
        "checked": _t(last[0]) if last else None,
    }


def set_watch(con, mid, code, on, find):
    code = str(code or "").strip().upper()
    if not re.fullmatch(r"[0-9A-Z]{6}", code):
        raise Bad("종목코드 6자리가 필요합니다.")
    if not on:
        con.execute("delete from watch where member_id=%s and code=%s", (mid, code))
        return None
    con.execute("select 1 from member where id=%s for update", (mid,))  # 동시에 눌러도 개수 제한을 지킨다
    if con.execute("select count(*) from watch where member_id=%s and code<>%s", (mid, code)).fetchone()[0] >= WATCH_MAX:
        raise Bad(f"관심 종목은 {WATCH_MAX}개까지 담을 수 있어요.")
    name, corp, stock = find(code)
    if not corp or stock != code:
        raise Bad("해당 종목을 찾지 못했어요.", 404)
    con.execute("insert into watch(member_id,code,corp,name) values(%s,%s,%s,%s) on conflict do nothing", (mid, code, corp, name))
    return code


def set_push(con, mid, body):
    if body.get("off"):
        con.execute("delete from push where endpoint=%s and member_id=%s", (str(body["off"]), mid))
        return
    sub = body.get("sub") or {}
    ep, keys = str(sub.get("endpoint") or ""), sub.get("keys") or {}
    try:
        good = push_ok(ep) and len(unb64(keys["p256dh"])) == 65 and len(unb64(keys["auth"])) == 16
    except (KeyError, ValueError, TypeError):
        good = False
    if not good:
        raise Bad("이 기기의 알림 주소를 읽지 못했어요.")
    con.execute("""insert into push(endpoint,member_id,p256dh,auth) values(%s,%s,%s,%s)
                   on conflict(endpoint) do update set member_id=excluded.member_id,p256dh=excluded.p256dh,auth=excluded.auth""",
                (ep, mid, keys["p256dh"], keys["auth"]))
    # 한 사람에 기기 5대까지. 오래된 것부터 뺀다
    con.execute("""delete from push where member_id=%s and endpoint not in
                   (select endpoint from push where member_id=%s order by created desc limit 5)""", (mid, mid))


# ------------------------------------------------------------ 새 공시·CB 변동 찾기

CB_RE = re.compile(r"전환(사채|가액|청구|가격)|만기전.{0,2}(취득|사채)|자기.{0,4}사채|사채.{0,8}(매도|소각)")
MONEY_RE = re.compile(CB_RE.pattern + r"|신주인수권|교환사채|유상증자|무상증자|감자|증권발행결과")


def snap(status):
    """get_cb_status 결과에서 비교할 값만 뽑는다."""
    if status.get("error") or not (status.get("회차별") or status.get("info")):
        raise ValueError("CB 현황을 읽지 못함")
    return [{"no": r.get("회차"), "left": r.get("미전환 잔액(원)"), "price": r.get("현재 전환가(원)"),
             "shares": r.get("전환 가능 주식 수"), "own": r.get("회사 보유분(원)"),
             "from": (r.get("전환청구기간") or "")[:10] or None,
             "to": (r.get("전환청구기간") or "").partition("~")[2].strip() or None} for r in status.get("회차별") or []]


def _eok(v):
    return "–" if v is None else f"{v / 1e8:,.1f}".removesuffix(".0") + "억"


def diff(old, new):
    """두 CB 현황의 달라진 점을 문장으로."""
    a, b, out = {str(r["no"]): r for r in old}, {str(r["no"]): r for r in new}, []
    for no, r in b.items():
        o = a.get(no)
        if not o:
            out.append(f"{no}회차 새 CB {_eok(r['left'])}, 전환가 {r['price']:,}원" if r["price"] else f"{no}회차 새 CB {_eok(r['left'])}")
            continue
        parts = []
        if o["price"] and r["price"] and o["price"] != r["price"]:
            parts.append(f"전환가 {o['price']:,}원 → {r['price']:,}원")
        if o["left"] is not None and r["left"] is not None and o["left"] != r["left"]:
            parts.append(f"남은 금액 {_eok(o['left'])} → {_eok(r['left'])}")
        if (o["own"] or 0) != (r["own"] or 0):
            parts.append(f"회사 보유분 {_eok(o['own'] or 0)} → {_eok(r['own'] or 0)}")
        if parts:
            if o["shares"] and r["shares"] and o["shares"] != r["shares"]:
                parts.append(f"전환 가능 주식 {o['shares']:,}주 → {r['shares']:,}주")
            out.append(f"{no}회차 " + ", ".join(parts))
    out += [f"{no}회차 CB가 남은 금액 없이 정리됨" for no in a if no not in b]
    return out


def save_snap(con, code, rows):
    con.execute("insert into cb_snap(code,rows) values(%s,%s) on conflict(code) do update set rows=excluded.rows, at=now()",
                (code, json.dumps(rows, ensure_ascii=False)))


def first_snap(code, cb_status):
    """관심 종목에 담자마자 지금 CB 상태를 적어 둔다(다음에 달라진 점을 알려 주려고)."""
    try:
        with connect() as con:
            old = con.execute("select rows from cb_snap where code=%s", (code,)).fetchone()
        if old and all("to" in r for r in old[0]):
            return
        rows = snap(cb_status(code))  # 오래 걸리니 저장소 연결을 닫아 두고 읽는다
        if old:  # 예전에 적어 둔 것에는 전환 기간의 끝이 없다. 그 칸만 채우고 나머지는 다음 공시와 비교하게 그대로 둔다
            end = {str(r["no"]): r["to"] for r in rows}
            rows = [{**r, "to": end.get(str(r["no"]))} for r in old[0]]
        with connect() as con:
            save_snap(con, code, rows)
            con.commit()
    except Exception as ex:
        print("cb snapshot failed:", code, type(ex).__name__)


# ------------------------------------------------------------ 주가가 CB 전환가에 닿았는지

REARM = 0.95  # 한 번 알린 뒤에는 주가가 전환가의 95% 아래로 내려갔다가 다시 닿아야 또 알린다


def live(r, today):
    """지금 주식으로 바뀌어 나올 수 있는 회차인지: 전환가를 알고, 회사 밖에 남은 CB가 있고, 전환청구 기간 안."""
    return bool(r.get("price") and (r.get("left") or 0) - (r.get("own") or 0) > 0
                and r.get("from") and r["from"] <= today.isoformat() <= (r.get("to") or "9999"))


def touch_step(old, conv, q):
    """전환가 conv와 시세 q로 회차의 새 상태와 지금 알릴지를 정한다.
    old = 지난번 상태 {"conv","up","px","day"} 또는 None. up은 '전환가에 닿은 것으로 이미 셈했음'."""
    px, day = q["price"], q.get("day") or ""
    up, ring = px >= conv, False
    if old:
        # 감자·액면분할·무상증자로 기준가가 바뀐 날은 주가가 오르내린 것이 아니다. 알리지 않고 상태만 새로 잡는다
        base = px / (1 + (q.get("chg") or 0) / 100)
        jump = day > old["day"] and not 0.8 <= base / old["px"] <= 1.25
        if not jump:
            if old["up"]:  # 전환가가 올라 주가보다 높아졌으면 새 전환가로 다시 기다린다
                up = px > conv * REARM and not (conv != old["conv"] and px < conv)
            ring = up and not old["up"]
    return {"conv": conv, "up": up, "px": px, "day": day}, ring


def _man(n):
    return f"{n / 1e4:,.0f}만 주" if n >= 1e4 else f"{n:,.0f}주"


def touch_text(r, q, old_conv, today):
    px, conv = q["price"], r["price"]
    day = q.get("day") or ""
    when = "지금 주가" if day == today.isoformat() else f"{int(day[5:7])}월 {int(day[8:10])}일 종가" if len(day) == 10 else "최근 주가"
    out = f"{when} {px:,.0f}원, 전환가 {conv:,.0f}원이에요."
    if old_conv and conv < old_conv:
        out += f" 전환가가 {old_conv:,.0f}원에서 낮아졌어요."
    new = (r["left"] - (r.get("own") or 0)) // conv
    total = (q.get("cap") or 0) * 1e8 / px  # 시가총액(억 원) ÷ 주가 = 지금 주식 수
    share = new / total * 100 if total else None
    out += (" 이 값부터는 CB를 주식으로 바꿔 팔면 차익이 날 수 있어요. "
            f"남은 CB가 모두 바뀌면 새 주식이 약 {_man(new)} 나와요")
    return f"주가가 {r['no']}회차 CB 전환가에 닿았어요", out + (f"(지금 주식 수의 {share:.{0 if share >= 10 else 1}f}%)." if share else ".")


def check_touch(con, by_corp, prices, today, add):
    """관심 종목의 주가가 전환가에 닿았으면 add로 알림을 적는다. 저장까지 한꺼번에 한다."""
    names = {c["code"]: c for c in by_corp.values()}
    snaps = con.execute("select code,rows from cb_snap where code=any(%s)", (list(names),)).fetchall()
    todo = [(code, r) for code, rows in snaps for r in rows if live(r, today)]
    con.commit()  # 시세를 받는 동안 저장소를 붙들지 않는다
    quotes = {q["code"]: q for q in prices(sorted({code for code, _ in todo}))} if todo else {}
    old = {(c, n): {"conv": v, "up": u, "px": p, "day": d} for c, n, v, u, p, d in
           con.execute("select code,no,conv,up,px,day from cb_touch").fetchall()}
    for key in old.keys() - {(code, str(r["no"])) for code, r in todo}:  # 이제 아무도 안 담았거나 끝난 회차
        con.execute("delete from cb_touch where code=%s and no=%s", key)
    for code, r in todo:
        q, no = quotes.get(code), str(r["no"])
        if not q or not q.get("price") or q.get("halt"):
            continue
        was = old.get((code, no))
        new, ring = touch_step(was, r["price"], q)
        con.execute("""insert into cb_touch(code,no,conv,up,px,day) values(%s,%s,%s,%s,%s,%s) on conflict(code,no)
                       do update set conv=excluded.conv,up=excluded.up,px=excluded.px,day=excluded.day""",
                    (code, no, new["conv"], new["up"], new["px"], new["day"]))
        if ring:
            title, body = touch_text(r, q, was["conv"], today)
            for mid, _, _, touch in names[code]["who"]:
                if touch:
                    add(mid, f"touch:{code}:{no}:{today.isoformat()}", names[code], title, body, f"review.html#{code}")
    con.commit()


def later(fn, *args):
    """응답을 먼저 보내고 뒤에서 이어 한다."""
    threading.Thread(target=fn, args=args, daemon=True).start()


def _filings(dart, start, end):
    """그 기간에 올라온 전체 공시(오래된 것부터). 관심 종목 수와 상관없이 조회 횟수가 일정하다."""
    out, page = [], 1
    while page <= 60:
        d = dart("list.json", bgn_de=start.strftime("%Y%m%d"), end_de=end.strftime("%Y%m%d"), page_no=page, page_count=100)
        if not d:
            break
        out += d.get("list", [])
        if page >= int(d.get("total_page") or 1):
            break
        page += 1
    return sorted(out, key=lambda r: r["rcept_no"])


def _push_news(con, news):
    """회원마다 새 알림을 보낸다. 네 건부터는 하나로 묶는다."""
    sent = 0
    for mid, items in news.items():
        if len(items) <= 3:
            for name, title, body in items:
                sent += send_push(con, mid, f"{name} 새 소식", title + (f"\n{body}" if body else ""))
        else:
            names = list(dict.fromkeys(i[0] for i in items))
            sent += send_push(con, mid, f"관심 종목 새 소식 {len(items)}건", ", ".join(names[:5]) + (" 외" if len(names) > 5 else ""))
    return sent


def run_alerts(dart, cb_status, prices=None, now=None):
    now = now or datetime.now(KST)
    today = now.date()
    with connect() as con:
        # 동시에 여러 번 불려도 하나만 돈다
        got = con.execute("""insert into meta(k,v) values('run','') on conflict(k) do update set at=now()
                             where meta.at < now()-make_interval(secs=>%s) returning k""", (RUN_GAP,)).fetchone()
        con.commit()
        if not got:
            return {"ok": True, "skipped": "방금 확인했어요"}
        rows = con.execute("""select w.code,w.corp,w.name,w.member_id,w.added,m.want,m.touch from watch w
                              join member m on m.id=w.member_id""").fetchall()
        by_corp = {}
        for code, corp, name, mid, added, want, touch in rows:
            by_corp.setdefault(corp, {"code": code, "name": name, "who": []})["who"].append((mid, added.astimezone(KST).date(), want, touch))
        con.commit()
        news = {}  # 회원 → 이번에 새로 생긴 알림

        def add(mid, key, c, title, body, url):
            r = con.execute("""insert into alert(member_id,key,code,name,title,body,url) values(%s,%s,%s,%s,%s,%s,%s)
                               on conflict do nothing returning id""", (mid, key, c["code"], c["name"], title, body, url)).fetchone()
            if r:
                news.setdefault(mid, []).append((c["name"], title, body))

        n = 0
        if by_corp:
            day = _meta(con, "day")
            start = max(datetime.strptime(day, "%Y-%m-%d").date() if day else today, today - timedelta(days=7))
            con.commit()
            filings = [f for f in _filings(dart, min(start, today), today) if f.get("corp_code") in by_corp]
            nos = [f["rcept_no"] for f in filings]
            seen = {r[0] for r in con.execute("select rcept_no from filing_seen where rcept_no=any(%s)", (nos,)).fetchall()}
            con.commit()
            fresh = [f for f in filings if f["rcept_no"] not in seen]
            title_of = lambda f: re.sub(r"\s+", " ", f["report_nm"]).strip()
            # CB 공시가 새로 뜬 회사는 회차별 현황을 다시 읽어 전과 비교한다
            changes, snaps = {}, {}
            for corp in {f["corp_code"] for f in fresh if CB_RE.search(title_of(f))}:
                code = by_corp[corp]["code"]
                old = con.execute("select rows from cb_snap where code=%s", (code,)).fetchone()
                con.commit()  # 오래 걸리는 조회 동안 저장소를 붙들지 않는다
                try:
                    snaps[code] = snap(cb_status(code))
                    changes[corp] = diff(old[0], snaps[code]) if old else []
                except Exception as ex:
                    print("cb status failed:", code, type(ex).__name__)
                    # 옛 전환가로 알리지 않게 적어 둔 것을 비운다. 아래에서 다시 읽어 채운다
                    con.execute("delete from cb_snap where code=%s", (code,))
            last_cb = {f["corp_code"]: f["rcept_no"] for f in fresh if CB_RE.search(title_of(f))}
            for f in fresh:
                c, title = by_corp[f["corp_code"]], title_of(f)
                body = " / ".join(changes.get(f["corp_code"]) or []) if last_cb.get(f["corp_code"]) == f["rcept_no"] else ""
                fday = datetime.strptime(f["rcept_dt"], "%Y%m%d").date()
                for mid, added, want, _ in c["who"]:
                    if fday < added or (want == "cb" and not MONEY_RE.search(title)):
                        continue
                    add(mid, f["rcept_no"], c, title, body, f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={f['rcept_no']}")
                con.execute("insert into filing_seen(rcept_no) values(%s) on conflict do nothing", (f["rcept_no"],))
                n += 1
            for code, s in snaps.items():
                save_snap(con, code, s)
            # 전환 기간이 시작되는 날 알림
            have = dict(con.execute("select code,rows from cb_snap where code=any(%s)", ([c["code"] for c in by_corp.values()],)).fetchall())
            for c in by_corp.values():
                for r in have.get(c["code"]) or []:
                    try:
                        d0 = datetime.strptime(r["from"] or "", "%Y-%m-%d").date()
                    except ValueError:
                        continue
                    if not today - timedelta(days=3) < d0 <= today:
                        continue
                    for mid, added, _, _ in c["who"]:
                        if added <= d0:
                            add(mid, f"cbstart:{c['code']}:{r['no']}:{r['from']}", c, f"{r['no']}회차 CB 전환 기간 시작",
                                f"남은 금액 {_eok(r['left'])}" + (f", 전환가 {r['price']:,}원" if r["price"] else ""), f"review.html#{c['code']}")
        _set_meta(con, "day", today.isoformat())
        _set_meta(con, "ok", "")
        con.execute("delete from filing_seen where at<now()-interval '30 days'")
        con.execute("delete from alert where created<now()-interval '180 days'")
        con.commit()  # 여기까지 한꺼번에 저장. 중간에 끊기면 다음번에 처음부터 다시 한다

        sent, alerts = _push_news(con, news), sum(map(len, news.values()))
        # 전환가 확인은 공시 알림을 다 보낸 뒤에 따로 한다. 시세를 못 받아도 공시 알림은 그대로 간다
        news.clear()
        touched = 0
        if by_corp and prices:
            try:
                check_touch(con, by_corp, prices, today, add)
                touched = sum(map(len, news.values()))
                sent += _push_news(con, news)
            except Exception as ex:
                con.rollback()
                touched = None
                print("touch check failed:", type(ex).__name__)
        # 처음 담을 때 CB 현황을 못 읽은 종목은 여기서 조금씩 채운다
        todo = con.execute("""select distinct code from watch where code not in
                              (select code from cb_snap where not rows @? '$[*] ? (!exists(@.to))') limit 3""").fetchall()
        con.commit()
    for (code,) in todo:
        first_snap(code, cb_status)
    return {"ok": True, "stocks": len(by_corp), "filings": n, "alerts": alerts, "touched": touched, "pushed": sent}


# ------------------------------------------------------------ 주소 붙이기

def routes(limited, find, cb_status, dart, quotes):
    """web_api.py가 넘겨주는 함수로 Starlette 주소 목록을 만든다."""
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    def answer(data, status=200):
        return JSONResponse(data, status_code=status, headers={"Cache-Control": "no-store"})

    def handler(fn, cost=1, auth=False):
        async def h(request):
            if limited(request, cost):
                return answer({"error": "요청이 너무 많습니다. 1분 뒤 다시 시도해 주세요."}, 429)
            body = {}
            if request.method == "POST":
                raw = b""
                async for chunk in request.stream():
                    raw += chunk
                    if len(raw) > 20000:
                        return answer({"error": "요청이 너무 큽니다."}, 413)
                try:
                    body = json.loads(raw or b"{}")
                except ValueError:
                    body = None
                if not isinstance(body, dict):
                    return answer({"error": "잘못된 요청입니다."}, 400)
            token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
            body["_ip"] = client_ip(request)

            def work():
                if not auth:
                    return fn(body)
                with connect() as con:
                    mid = who(con, token)
                    out = fn(con, mid, body)
                    con.commit()
                    return out
            try:
                return answer(await run_in_threadpool(work))
            except Bad as ex:
                return answer({"error": str(ex)}, ex.status)
            except Exception as ex:  # 저장소 주소 같은 속사정은 화면에 내보내지 않는다
                print("member error:", request.url.path, type(ex).__name__)
                return answer({"error": "잠시 문제가 생겼어요. 조금 뒤 다시 해 주세요."}, 500)
        return h

    def config(_):
        if not db_url():
            return {"ready": False}
        with connect() as con:
            return {"ready": True, "vapid": vapid(con)[1]}

    def watch(con, mid, b):
        code = set_watch(con, mid, b.get("code"), bool(b.get("on")), find)
        con.commit()
        if code:
            later(first_snap, code, cb_status)
        return {"codes": [r[0] for r in con.execute("select code from watch where member_id=%s", (mid,)).fetchall()]}

    def settings(con, mid, b):
        if isinstance(b.get("touch"), bool):
            con.execute("update member set touch=%s where id=%s", (b["touch"], mid))
        elif b.get("want") in ("all", "cb"):
            con.execute("update member set want=%s where id=%s", (b["want"], mid))
        else:
            raise Bad("잘못된 요청입니다.")
        want, touch = con.execute("select want,touch from member where id=%s", (mid,)).fetchone()
        return {"want": want, "touch": touch}

    def push(con, mid, b):
        set_push(con, mid, b)
        return {"ok": True}

    def test(con, mid, _):
        n = send_push(con, mid, "저평가 주식찾기 알림이 켜졌어요", "관심 종목에 새 공시나 CB 변동이 생기면 이렇게 알려 드려요.", tag="test")
        if not n:
            raise Bad("이 기기로 알림을 보내지 못했어요. 알림을 껐다가 다시 켜 주세요.", 409)
        return {"sent": n}

    def delete(con, mid, _):
        con.execute("delete from member where id=%s", (mid,))
        return {"ok": True}

    async def logout(request):
        token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()

        def work():
            with connect() as con:
                con.execute("delete from session where hash=%s", (_hash(token),))
        try:
            await run_in_threadpool(work)
        except Exception as ex:
            print("logout failed:", type(ex).__name__)
        return answer({"ok": True})

    async def quote(request):
        codes = [c for c in request.query_params.get("codes", "").upper().split(",") if re.fullmatch(r"[0-9A-Z]{6}", c)][:WATCH_MAX]
        if limited(request, 2):
            return answer({"error": "요청이 너무 많습니다. 1분 뒤 다시 시도해 주세요."}, 429)
        try:
            return answer({"rows": await run_in_threadpool(quotes, codes)})
        except Exception as ex:
            print("quotes failed:", type(ex).__name__)
            return answer({"error": "시세를 가져오지 못했어요."}, 502)

    def run(_):
        if not db_url():
            return {"ok": True, "skipped": "회원 저장소가 아직 없어요"}
        return run_alerts(dart, cb_status, quotes)

    P, G = ["POST"], ["GET"]
    return [
        Route("/api/member/config", handler(config), methods=G),
        Route("/api/member/signup", handler(lambda b: signup(b["_ip"]), 4), methods=P),
        Route("/api/member/login", handler(lambda b: login(b.get("code")), 10), methods=P),
        Route("/api/member/me", handler(lambda c, m, b: me(c, m), auth=True), methods=G),
        Route("/api/member/watch", handler(watch, 2, True), methods=P),
        Route("/api/member/settings", handler(settings, 1, True), methods=P),
        Route("/api/member/push", handler(push, 2, True), methods=P),
        Route("/api/member/test", handler(test, 10, True), methods=P),
        Route("/api/member/delete", handler(delete, 1, True), methods=P),
        Route("/api/member/logout", logout, methods=P),
        Route("/api/quotes", quote, methods=G),
        Route("/api/alerts/run", handler(run), methods=P),
    ]
