#!/usr/bin/env python3
"""retain CLI: read the retain lending protocol on Elysium (chain 99901), verify loan cells,
quote a lender's terms and build unsigned transactions.

This tool only reads. It never takes a private key, mnemonic or password, and it never
broadcasts: write actions print calldata and a `cast send` line for you to sign elsewhere.
Python 3 standard library only.
"""
import argparse
import base64
import binascii
import datetime
import decimal
import http.client
import json
import math
import random
import re
import shlex
import socket
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

VERSION = "1.0"
USER_AGENT = "retain-cli/" + VERSION
CHAIN_ID = 99901
DEFAULT_RPC = "https://rpc.elysium.kinetiq.xyz"
DEFAULT_DATA = "https://data.retaincount.xyz"
DEFAULT_SITE = "https://retaincount.xyz"
DEFAULT_ESCROW = "0x1c3ad48dedf52fd1ea547535ebaada89eebec81d"
DEFAULT_LENS = "0xd3b8b21e3d1b843309eadf905c6cc178a5edc712"
DEFAULT_CELL_IMPL = "0xda2034cb9ddcf713da41a36a86a588987b9b5f55"
DEFAULT_RETAIN = "0x95b1a956c528cad84ae1781896f9a798c38e2dc8"
CLI_PATH = "contracts/script/retain_cli.py"

WAD = 10**18
DAY = 86400
GAS_FLOOR = 1_500_000_000  # 1.5 gwei, the wallet policy floor for maxFeePerGas
MIN_OFFER_HYPE = 10**16
MIN_BORROW_HYPE = 10**16
MAX_RATE_BPS = 5000
TERM_DAYS = (3, 7, 14)
HISTORY_DAYS = 30  # the site shows the last 30 days of hourly closes
SCENARIOS = ("0", "-0.30", "-0.50", "-0.70")
PAGE = 200  # rows per Lens page request
STATUS = {0: "NONE", 1: "ACTIVE", 2: "REPAID", 3: "DEFAULTED"}
CELL_PREFIX = "363d3d373d3d3d363d73"
CELL_SUFFIX = "5af43d82803e903d91602b57fd5bf3"
ALLOWED_METHODS = frozenset(
    ("eth_chainId", "eth_blockNumber", "eth_getBlockByNumber", "eth_call", "eth_getCode")
)
MAX_BODY = 32 * 1024 * 1024
DEC = decimal.Context(prec=90, rounding=decimal.ROUND_HALF_EVEN)


class CliError(Exception):
    """A failure that ends the command with exit code 1."""


class UsageError(Exception):
    """A bad combination of options; exit code 2."""


class DataError(CliError):
    """The data URL could not be read."""


class RpcError(Exception):
    """A JSON-RPC error object returned for one request of a batch."""

    def __init__(self, message, code=None, data=None):
        super().__init__(message)
        self.code = code
        self.data = data


# ---------------------------------------------------------------- keccak-256

_MASK = (1 << 64) - 1


def _round_constants():
    bits, r = [], 1
    for _ in range(7 * 24):
        bits.append(r & 1)
        r <<= 1
        if r & 0x100:
            r ^= 0x171
    return [sum(bits[7 * i + j] << ((1 << j) - 1) for j in range(7)) for i in range(24)]


def _rotations():
    rot = [[0] * 5 for _ in range(5)]
    x, y = 1, 0
    for t in range(24):
        rot[x][y] = ((t + 1) * (t + 2) // 2) % 64
        x, y = y, (2 * x + 3 * y) % 5
    return rot


_RC = _round_constants()
_ROT = _rotations()


def _rol(v, n):
    return ((v << n) | (v >> (64 - n))) & _MASK


def _keccak_f(a):
    for rc in _RC:
        c = [a[x] ^ a[x + 5] ^ a[x + 10] ^ a[x + 15] ^ a[x + 20] for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rol(c[(x + 1) % 5], 1) for x in range(5)]
        a = [a[i] ^ d[i % 5] for i in range(25)]
        b = [0] * 25
        for x in range(5):
            for y in range(5):
                b[y + 5 * ((2 * x + 3 * y) % 5)] = _rol(a[x + 5 * y], _ROT[x][y])
        a = [b[i] ^ (~b[(i + 1) % 5 + i - i % 5] & b[(i + 2) % 5 + i - i % 5]) for i in range(25)]
        a[0] ^= rc
    return a


def keccak256(data):
    """Keccak-256 as used by Ethereum (original 0x01 padding, not NIST SHA3-256)."""
    rate = 136
    msg = bytearray(data)
    pad = rate - len(msg) % rate
    msg += b"\x81" if pad == 1 else b"\x01" + b"\x00" * (pad - 2) + b"\x80"
    state = [0] * 25
    for off in range(0, len(msg), rate):
        for i in range(rate // 8):
            state[i] ^= int.from_bytes(msg[off + 8 * i : off + 8 * i + 8], "little")
        state = _keccak_f(state)
    return b"".join(state[i].to_bytes(8, "little") for i in range(4))


def selector(signature):
    return keccak256(signature.encode()).hex()[:8]


# ---------------------------------------------------------------- signatures

SIG = {
    # RetainEscrow
    "createOffer": "createOffer(address,uint256,uint8,uint16,uint256)",
    "cancelOffer": "cancelOffer(uint256)",
    "borrow": "borrow(uint256,uint256,uint256)",
    "repay": "repay(uint256)",
    "claimDefault": "claimDefault(uint256)",
    "reserveRoll": "reserveRoll(uint256,uint256)",
    "executeReservedRoll": "executeReservedRoll(uint256)",
    "offers": "offers(uint256)",
    "loans": "loans(uint256)",
    "reservations": "reservations(uint256)",
    "cellImpl": "cellImpl()",
    "retainToken": "retainToken()",
    # RetainLens
    "protocolState": "protocolState()",
    "getOffers": "getOffers(uint256,uint256)",
    "getLoans": "getLoans(uint256,uint256)",
    "getRefiLines": "getRefiLines(uint256,uint256)",
    "quoteBorrow": "quoteBorrow(uint256,uint256)",
    "quoteRoll": "quoteRoll(uint256,uint256)",
    # ERC20
    "approve": "approve(address,uint256)",
    "allowance": "allowance(address,address)",
    "balanceOf": "balanceOf(address)",
    "decimals": "decimals()",
    "symbol": "symbol()",
}
CONTRACT_FUNCTIONS = {
    "RetainEscrow": ("createOffer", "cancelOffer", "borrow", "repay", "claimDefault", "reserveRoll",
                     "executeReservedRoll", "offers", "loans", "reservations", "cellImpl", "retainToken"),
    "RetainLens": ("protocolState", "getOffers", "getLoans", "getRefiLines", "quoteBorrow", "quoteRoll"),
    "ERC20": ("approve", "allowance", "balanceOf", "decimals", "symbol"),
}
PARAMS = {
    "createOffer": ("collateral", "hypePerToken", "termDays", "rateBps", "minBorrowHype"),
    "cancelOffer": ("offerId",),
    "borrow": ("offerId", "count", "minPrincipalHype"),
    "repay": ("loanId",),
    "claimDefault": ("loanId",),
    "reserveRoll": ("loanId", "refiLineId"),
    "executeReservedRoll": ("loanId",),
    "approve": ("spender", "amount"),
}
ESCROW_ERRORS = (
    "AlreadyReserved()", "AutoExecuteAlreadySet()", "AutoExecuteNotSet()", "BondUnavailable()",
    "CollateralMismatch()", "FailedDeployment()", "HypeTransferFailed()", "InsufficientBalance(uint256,uint256)",
    "InsufficientLiquidity()", "InsufficientRewardGas()", "InvalidReserveExpiry()", "InvalidTerms()",
    "InvalidToken()", "LineInactive()", "LoanMatured()", "LoanNotActive()", "LoanNotMatured()",
    "NoReservation()", "PrincipalBelowMinimum()", "ReentrancyGuardReentrantCall()", "ReservationExpired()",
    "ReservationStillLive()", "RetainTokenNotSet()", "RetainTransferMismatch()",
    "SafeCastOverflowedUintDowncast(uint8,uint256)", "SafeERC20FailedOperation(address)", "TokenAlreadySet()",
    "TopUpExceedsLimit()", "Unauthorized()", "UnauthorizedSetter()", "WrongValue()",
)
ERC20_ERRORS = (
    "ERC20InsufficientAllowance(address,uint256,uint256)", "ERC20InsufficientBalance(address,uint256,uint256)",
    "ERC20InvalidApprover(address)", "ERC20InvalidReceiver(address)", "ERC20InvalidSender(address)",
    "ERC20InvalidSpender(address)",
)
STANDARD_ERRORS = ("Error(string)", "Panic(uint256)")

SEL = {name: selector(sig) for name, sig in SIG.items()}
ERRORS = {selector(sig): sig for sig in ESCROW_ERRORS + ERC20_ERRORS + STANDARD_ERRORS}


# ---------------------------------------------------------------- ABI encoding and decoding

def arg_types(signature):
    inner = signature[signature.index("(") + 1 : -1]
    return inner.split(",") if inner else []


def encode_word(kind, value):
    if kind == "address":
        return "0" * 24 + normalize_address(value)[2:]
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValueError("bool expected")
        return format(int(value), "064x")
    bits = int(kind[4:]) if kind.startswith("uint") and kind[4:].isdigit() else 0
    if not bits or isinstance(value, bool) or not isinstance(value, int) or value < 0 or value >> bits:
        raise ValueError(f"{value!r} does not fit {kind}")
    return format(value, "064x")


def encode_call(name, *values):
    kinds = arg_types(SIG[name])
    if len(kinds) != len(values):
        raise ValueError(f"{SIG[name]} takes {len(kinds)} arguments")
    return "0x" + SEL[name] + "".join(encode_word(k, v) for k, v in zip(kinds, values))


def words(data, count=None, what="return data"):
    if not isinstance(data, str) or not data.startswith("0x"):
        raise CliError(f"unexpected {what}")
    body = data[2:]
    if len(body) % 64 or not re.fullmatch(r"[0-9a-fA-F]*", body):
        raise CliError(f"malformed {what}")
    out = [int(body[i : i + 64], 16) for i in range(0, len(body), 64)]
    if count is not None and len(out) < count:
        raise CliError(f"short {what}: {len(out)} words, expected {count}")
    return out


def as_uint(word, bits=256):
    if word >> bits:
        raise CliError(f"value does not fit uint{bits}")
    return word


def as_address(word):
    if word >> 160:
        raise CliError("dirty address word")
    return "0x" + format(word, "040x")


def as_bool(word):
    if word > 1:
        raise CliError("dirty bool word")
    return word == 1


def decode_offer(w):
    return {
        "lender": as_address(w[0]),
        "termDays": as_uint(w[1], 8),
        "rateBps": as_uint(w[2], 16),
        "collateral": as_address(w[3]),
        "hypePerToken": w[4],
        "minBorrowHype": w[5],
        "available": w[6],
    }


def decode_loan(w):
    status = as_uint(w[1], 8)
    if status not in STATUS:
        raise CliError(f"unknown loan status {status}")
    return {
        "borrower": as_address(w[0]),
        "status": status,
        "maturity": as_uint(w[2], 64),
        "lender": as_address(w[3]),
        "collateral": as_address(w[4]),
        "cell": as_address(w[5]),
        "count": w[6],
        "repayAmount": w[7],
    }


def decode_reservation(w):
    return {
        "lineId": w[0],
        "hype": w[1],
        "retainDeposit": w[2],
        "preFundedTopUp": w[3],
        "autoExecute": as_bool(w[4]),
        "submitter": as_address(w[5]),
        "maxTopUpHype": w[6],
    }


def decode_line(w):
    return {
        "lender": as_address(w[0]),
        "active": as_bool(w[1]),
        "reserveExpiry": as_uint(w[2], 64),
        "collateral": as_address(w[3]),
        "refiInterestBps": as_uint(w[4], 16),
        "refiDuration": as_uint(w[5], 32),
        "commitmentFeeBps": as_uint(w[6], 16),
        "refiPrincipalPerToken": w[7],
        "free": w[8],
        "reserved": w[9],
        "bondRetain": w[10],
    }


PROTOCOL_FIELDS = ("escrow", "cellImpl", "retainToken", "tokenSetter", "retainPerHype", "lenderLineBond",
                   "offerCount", "loanCount", "refiLineCount", "minOfferHype", "minBorrowHype", "maxRateBps",
                   "maxCommitmentFeeBps", "timestamp")


def decode_protocol_state(data):
    w = words(data, 14, "protocolState()")
    state = dict(zip(PROTOCOL_FIELDS, w))
    for key in PROTOCOL_FIELDS[:4]:
        state[key] = as_address(state[key])
    return state


def decode_rows(data, width, what):
    w = words(data, 2, what)
    if w[0] != 32:
        raise CliError(f"unexpected array offset in {what}")
    length = w[1]
    if len(w) != 2 + length * width:
        raise CliError(f"{what}: {len(w) - 2} words for {length} rows of {width}")
    return [w[2 + i * width : 2 + (i + 1) * width] for i in range(length)]


def decode_offer_rows(data):
    return [dict(id=r[0], **decode_offer(r[1:8])) for r in decode_rows(data, 8, "getOffers()")]


def decode_loan_rows(data):
    rows = []
    for r in decode_rows(data, 18, "getLoans()"):
        rows.append({"id": r[0], "loan": decode_loan(r[1:9]), "reservation": decode_reservation(r[9:16]),
                     "rc": as_uint(r[16], 8), "matured": as_bool(r[17])})
    return rows


def decode_line_rows(data):
    return [dict(id=r[0], **decode_line(r[1:12])) for r in decode_rows(data, 12, "getRefiLines()")]


def decode_quote_borrow(data):
    w = words(data, 4, "quoteBorrow()")
    return {"valid": as_bool(w[0]), "principal": w[1], "repayAmount": w[2], "maturityIfNow": w[3]}


ROLL_FIELDS = ("expiryOk", "reservable", "executable", "reservedHype", "commitmentFee", "retainDeposit",
               "refiUsed", "topUp", "newRepayAmount", "newMaturityIfNow")


def decode_quote_roll(data):
    w = words(data, 10, "quoteRoll()")
    quote = dict(zip(ROLL_FIELDS, w))
    for key in ROLL_FIELDS[:3]:
        quote[key] = as_bool(quote[key])
    return quote


def decode_text(data):
    """Decode an ABI string return, or a bytes32 one used by some older tokens."""
    raw = bytes.fromhex(data[2:]) if isinstance(data, str) and data.startswith("0x") else b""
    if len(raw) >= 64 and int.from_bytes(raw[:32], "big") == 32:
        size = int.from_bytes(raw[32:64], "big")
        if 64 + size <= len(raw):
            return raw[64 : 64 + size].decode("utf-8", "replace")
    if len(raw) == 32:
        return raw.rstrip(b"\x00").decode("utf-8", "replace")
    raise CliError("not a string")


def clean_text(text, limit=24):
    bidi = set("‎‏‪‫‬‭‮⁦⁧⁨⁩")
    kept = "".join(ch for ch in str(text) if ch.isprintable() and ch not in bidi).strip()
    return kept[:limit]


def decode_revert(data):
    """Name the error behind revert data, with its arguments."""
    if not isinstance(data, str) or not re.fullmatch(r"0x(?:[0-9a-fA-F]{2})*", data):
        return "reverted (no revert data)"
    if len(data) < 10:
        return "reverted without a reason"
    sig = ERRORS.get(data[2:10].lower())
    if sig is None:
        return f"reverted with unknown error 0x{data[2:10].lower()}"
    body = "0x" + data[10:]
    try:
        if sig == "Error(string)":
            return f"Error({decode_text(body)!r})"
        kinds = arg_types(sig)
        w = words(body, len(kinds), sig) if kinds else []
        if sig == "Panic(uint256)":
            return f"Panic(0x{w[0]:02x})"
        args = [as_address(v) if k == "address" else str(v) for k, v in zip(kinds, w)]
    except (CliError, ValueError):
        return f"{sig.split('(')[0]}(...)"
    return f"{sig.split('(')[0]}({', '.join(args)})"


def revert_data(err):
    data = err.data
    if isinstance(data, dict):
        data = data.get("data", data.get("result"))
    if isinstance(data, str) and re.fullmatch(r"0x[0-9a-fA-F]*", data):
        return data
    return None


# ---------------------------------------------------------------- input validation

def checksum_address(address):
    body = address[2:].lower()
    digest = keccak256(body.encode()).hex()
    return "0x" + "".join(ch.upper() if int(digest[i], 16) >= 8 else ch for i, ch in enumerate(body))


def normalize_address(value):
    if not isinstance(value, str) or not re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        raise ValueError("expected 0x followed by 40 hex digits")
    body = value[2:]
    if body != body.lower() and body != body.upper() and checksum_address(value) != value:
        raise ValueError("mixed-case address fails its EIP-55 checksum")
    return value.lower()


def arg_address(text):
    try:
        return normalize_address(text)
    except ValueError as err:
        raise argparse.ArgumentTypeError(f"{text!r}: {err}")


def arg_uint(bits):
    def parse(text):
        if not re.fullmatch(r"[0-9]{1,78}", text):
            raise argparse.ArgumentTypeError(f"{text!r}: expected a whole number in decimal digits")
        value = int(text)
        if value >> bits:
            raise argparse.ArgumentTypeError(f"{text!r}: does not fit uint{bits}")
        return value

    parse.__name__ = f"uint{bits}"
    return parse


def arg_id(text):
    value = arg_uint(256)(text)
    if value == 0:
        raise argparse.ArgumentTypeError("ids start at 1")
    return value


def arg_decimal(low, high=None, name="value"):
    def parse(text):
        if not re.fullmatch(r"[0-9]{1,30}(?:\.[0-9]{1,30})?|\.[0-9]{1,30}", text):
            raise argparse.ArgumentTypeError(f"{text!r}: expected a plain decimal number")
        value = decimal.Decimal(text)
        if value < decimal.Decimal(low) or (high is not None and value > decimal.Decimal(high)):
            span = f"between {low} and {high}" if high is not None else f"at least {low}"
            raise argparse.ArgumentTypeError(f"{name} must be {span}")
        return value

    parse.__name__ = name
    return parse


def arg_url(text):
    parts = urllib.parse.urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise argparse.ArgumentTypeError(f"{text!r}: expected an http(s) URL")
    return text.rstrip("/")


def arg_rate(text):
    value = arg_uint(16)(text)
    if value > MAX_RATE_BPS:
        raise argparse.ArgumentTypeError(f"rate must be between 0 and {MAX_RATE_BPS} bps")
    return value


# ---------------------------------------------------------------- transport

def _ipv4(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    target = socket.getaddrinfo(*address, socket.AF_INET, socket.SOCK_STREAM)[0][4]
    return socket.create_connection(target, timeout, source_address)


class _IPv4HTTP(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _ipv4


class _IPv4HTTPS(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _ipv4


class _HTTP(urllib.request.HTTPHandler):
    def http_open(self, request):
        return self.do_open(_IPv4HTTP, request)


class _HTTPS(urllib.request.HTTPSHandler):
    def https_open(self, request):
        return self.do_open(_IPv4HTTPS, request, context=self._context)


def opener():
    """urllib opener that only dials IPv4 (the Elysium public RPC stalls on IPv6)."""
    return urllib.request.build_opener(_HTTP(), _HTTPS())


def _pause(seconds):
    time.sleep(seconds)


def backoff(attempt):
    return float(2**attempt) + random.uniform(0, 0.25)


def _rate_limited(item):
    err = item.get("error") if isinstance(item, dict) else None
    if not isinstance(err, dict):
        return False
    text = str(err.get("message", "")).lower()
    return err.get("code") in (429, -32005, -32017) or "rate limit" in text or "too many requests" in text


def http_json(url, body=None, timeout=30, rate_tries=5, net_tries=3):
    """GET (body None) or POST a JSON body; retry 429 with exponential backoff and transient
    network failures a couple of times. Returns the parsed JSON document."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise CliError(f"invalid URL {url!r}")
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    rate, net = 0, 0
    while True:
        request = urllib.request.Request(url, body, headers)
        try:
            with opener().open(request, timeout=timeout) as resp:
                raw = resp.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY:
                raise CliError(f"response from {parts.hostname} is too large")
            return json.loads(raw)
        except urllib.error.HTTPError as err:
            if err.code == 429 and rate < rate_tries - 1:
                wait = backoff(rate)
                after = err.headers.get("Retry-After") if err.headers else None
                if after and after.isdigit():
                    wait = max(wait, min(float(after), 30.0))
                _pause(wait)
                rate += 1
                continue
            if err.code in (502, 503, 504) and net < net_tries - 1:
                _pause(1 + random.uniform(0, 0.25))
                net += 1
                continue
            raise CliError(f"HTTP {err.code} from {parts.hostname}")
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException, OSError) as err:
            if net < net_tries - 1:
                _pause(1 + random.uniform(0, 0.25))
                net += 1
                continue
            reason = getattr(err, "reason", err)
            raise CliError(f"cannot reach {parts.hostname}: {reason}")
        except ValueError:
            raise CliError(f"{parts.hostname} did not return JSON")


class HttpTransport:
    """Default JSON-RPC transport: POST the request or batch, return the parsed reply."""

    def __init__(self, url):
        self.url = url

    def __call__(self, payload):
        return http_json(self.url, json.dumps(payload).encode())


def fetch_json(url):
    """Default data fetcher for the public data URL."""
    try:
        return http_json(url)
    except CliError as err:
        raise DataError(str(err))


def rpc_gate(method):
    """Every RPC request passes here. Only read methods are allowed."""
    if method not in ALLOWED_METHODS:
        raise CliError(f"refusing RPC method {method!r}: this tool only reads")
    return method


class Rpc:
    def __init__(self, url, transport=None):
        self.url = url
        self.transport = transport
        self.requests = 0

    def batch(self, requests, rounds=5):
        """Send [(method, params), ...] as one request. Each result is the value or an RpcError.
        Items the RPC rate-limits are sent again on their own, after an exponential backoff."""
        payload = [{"jsonrpc": "2.0", "id": i, "method": rpc_gate(m), "params": p}
                   for i, (m, p) in enumerate(requests, 1)]
        if self.transport is None:
            self.transport = HttpTransport(self.url)
        results = [None] * len(payload)
        pending = list(range(len(payload)))
        for attempt in range(rounds):
            if not pending:
                break
            send = [payload[i] for i in pending]
            self.requests += 1
            reply = self.transport(send[0] if len(send) == 1 else send)
            items = reply if isinstance(reply, list) else [reply]
            whole = isinstance(reply, dict) and "error" in reply and reply.get("id") is None
            by_id = {item.get("id"): item for item in items if isinstance(item, dict)}
            limited = []
            for i in pending:
                item = reply if whole else by_id.get(payload[i]["id"])
                if item is None and len(send) == 1 and len(items) == 1 and isinstance(items[0], dict):
                    item = items[0]
                if item is None:
                    raise CliError(f"RPC reply is missing the answer to {payload[i]['method']}")
                if item.get("error") is not None:
                    err = item["error"] if isinstance(item["error"], dict) else {"message": str(item["error"])}
                    results[i] = RpcError(str(err.get("message", "error")), err.get("code"), err.get("data"))
                    if _rate_limited(item) and attempt < rounds - 1:
                        limited.append(i)
                else:
                    results[i] = item.get("result")
            if whole and not limited:
                raise CliError(f"RPC rejected the request: {reply['error']}")
            if limited:
                _pause(backoff(attempt))
            pending = limited
        return results

    def call(self, method, params):
        (result,) = self.batch([(method, params)])
        if isinstance(result, RpcError):
            raise CliError(f"{method} failed: {result}")
        return result


def maybe_uint(result):
    """The single uint word of a successful call, or None."""
    if not isinstance(result, str):
        return None
    try:
        w = words(result, 1)
    except CliError:
        return None
    return w[0] if len(w) == 1 else None


def need(result, what):
    if isinstance(result, RpcError):
        reason = decode_revert(revert_data(result)) if revert_data(result) else str(result)
        raise CliError(f"{what} failed: {reason}")
    if not isinstance(result, str):
        raise CliError(f"{what} returned nothing")
    return result


def _lagging(result):
    text = str(result).lower()
    return isinstance(result, RpcError) and any(
        s in text for s in ("header not found", "unknown block", "block not found", "missing trie node"))


class Chain:
    """All reads of one command, pinned to the block read once from eth_blockNumber."""

    def __init__(self, rpc):
        self.rpc = rpc
        self.number = None
        self.tag = None
        self.timestamp = None
        self.base_fee = None
        self.block_hash = None

    def pin(self):
        chain = self.rpc.call("eth_chainId", [])
        try:
            chain_id = int(chain, 16)
        except (TypeError, ValueError):
            raise CliError("eth_chainId returned no number")
        if chain_id != CHAIN_ID:
            raise CliError(f"the RPC serves chain {chain_id}, expected Elysium {CHAIN_ID}")
        number = self.rpc.call("eth_blockNumber", [])
        try:
            self.number = int(number, 16)
        except (TypeError, ValueError):
            raise CliError("eth_blockNumber returned no number")
        self.tag = hex(self.number)
        return self

    def call(self, to, data, sender=None, value=None):
        tx = {"to": to, "data": data}
        if sender is not None:
            tx = {"from": sender, "to": to, "data": data}
            if value:
                tx["value"] = hex(value)
        return ("eth_call", [tx, self.tag])

    def code(self, address):
        return ("eth_getCode", [address, self.tag])

    def read(self, requests):
        """Run requests at the pinned block in one batch; the first batch also reads the header."""
        if self.tag is None:
            raise CliError("internal: block not pinned")
        head = self.timestamp is None
        batch = ([("eth_getBlockByNumber", [self.tag, False])] if head else []) + list(requests)
        for attempt in range(3):
            results = self.rpc.batch(batch)
            lag = head and (results[0] is None or isinstance(results[0], RpcError))
            if lag or any(_lagging(r) for r in results):
                if attempt < 2:
                    _pause(1 + attempt)
                    continue
                raise CliError(f"the RPC does not serve block {self.number} yet; try again")
            break
        if head:
            header = results.pop(0)
            if not isinstance(header, dict):
                raise CliError(f"block {self.number} header missing")
            try:
                self.timestamp = int(header["timestamp"], 16)
                fee = header.get("baseFeePerGas")
                self.base_fee = int(fee, 16) if fee else None
                self.block_hash = header.get("hash")
            except (KeyError, TypeError, ValueError):
                raise CliError(f"block {self.number} header is malformed")
        return results

    def info(self):
        if self.number is None:
            return None
        return {"number": self.number, "hex": self.tag, "timestamp": self.timestamp,
                "utc": utc(self.timestamp) if self.timestamp is not None else None,
                "baseFeePerGas": str(self.base_fee) if self.base_fee is not None else None}

    def gas_price(self):
        if self.base_fee is None:
            return GAS_FLOOR
        return max(GAS_FLOOR, 2 * self.base_fee + 1)


# ---------------------------------------------------------------- formatting

def utc(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def utc_minutes(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def remaining(seconds):
    seconds = max(0, int(seconds))
    d, rest = divmod(seconds, DAY)
    return f"{d}d {rest // 3600:02d}h {rest % 3600 // 60:02d}m"


def age(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60:02d}s"
    return remaining(seconds)


def units(value, dec):
    """Exact decimal text of value / 10**dec."""
    if dec is None:
        return f"{value} base units"
    sign, value = ("-" if value < 0 else ""), abs(value)
    whole, frac = divmod(value, 10**dec)
    text = str(whole)
    tail = str(frac).rjust(dec, "0").rstrip("0") if dec else ""
    return sign + text + ("." + tail if tail else "")


def units_fixed(value, dec, places):
    """value / 10**dec rounded half up to `places` decimals."""
    sign, value = ("-" if value < 0 else ""), abs(value)
    if places >= dec:
        scaled = value * 10 ** (places - dec)
    else:
        step = 10 ** (dec - places)
        scaled = (value + step // 2) // step
    whole, frac = divmod(scaled, 10**places)
    if scaled == 0:
        sign = ""
    return sign + str(whole) + ("." + str(frac).rjust(places, "0") if places else "")


def hype(wei, places=6):
    return units_fixed(wei, 18, places)


def signed_hype(wei):
    text = hype(wei)
    return text if text.startswith("-") or text == hype(0) else "+" + text


def sig_digits(value, digits=10):
    """Plain (non-scientific) text of a Decimal with up to `digits` significant digits."""
    with decimal.localcontext(DEC):
        value = decimal.Decimal(value)
        if value == 0:
            return "0"
        places = max(0, digits - 1 - value.adjusted())
        text = format(value.quantize(decimal.Decimal(1).scaleb(-places), rounding=decimal.ROUND_HALF_UP), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def per_token(hpt, dec):
    """HYPE per whole token from hypePerToken (HYPE wei per 1e18 base units)."""
    if dec is None:
        return None
    with decimal.localcontext(DEC):
        return decimal.Decimal(hpt) * decimal.Decimal(10) ** dec / decimal.Decimal(10) ** 36


def pct(fraction, places=2):
    with decimal.localcontext(DEC):
        return format(decimal.Decimal(fraction) * 100, f".{places}f") + "%"


def short(address):
    return address[:6] + ".." + address[-4:] if address else "-"


def table(headers, rows, right=()):
    cols = [list(map(str, c)) for c in zip(headers, *rows)] if rows else [[h] for h in headers]
    widths = [max(len(x) for x in col) for col in cols]
    lines = []
    for r in [headers] + rows:
        cells = [str(v).rjust(widths[i]) if i in right else str(v).ljust(widths[i]) for i, v in enumerate(r)]
        lines.append("  ".join(cells).rstrip())
    lines.insert(1, "  ".join("-" * w for w in widths))
    return lines


def block_line(chain):
    return f"Elysium {CHAIN_ID} | block {chain.number} | {utc(chain.timestamp)}"


def jdump(doc):
    return json.dumps(doc, indent=2, sort_keys=False)


# ---------------------------------------------------------------- shared reads

class Ctx:
    def __init__(self, args, transport=None, fetch=None, out=None, err=None):
        self.args = args
        self.rpc = Rpc(args.rpc_url, transport)
        self.chain = Chain(self.rpc)
        self.fetch = fetch or fetch_json
        self.out = out or sys.stdout
        self.err = err or sys.stderr
        self.warnings = []

    def warn(self, text):
        if text not in self.warnings:
            self.warnings.append(text)

    def data(self, name):
        if self.args.rpc_only:
            raise DataError(f"{name} is on the data URL, which --rpc-only turns off")
        doc = self.fetch(self.args.data_url + "/" + name)
        if not isinstance(doc, dict):
            raise DataError(f"{name} is not a JSON object")
        return doc

    def note(self, text):
        self.err.write(f"note: {text}\n")


def token_meta(ctx, addresses, extra=()):
    """symbol() and decimals() for each address at the pinned block, in one batch with `extra`."""
    addresses = list(dict.fromkeys(addresses))
    reqs = []
    for a in addresses:
        reqs += [ctx.chain.call(a, encode_call("symbol")), ctx.chain.call(a, encode_call("decimals"))]
    results = ctx.chain.read(reqs + list(extra))
    meta = {}
    for i, a in enumerate(addresses):
        sym_raw, dec_raw = results[2 * i], results[2 * i + 1]
        symbol = None
        if isinstance(sym_raw, str):
            try:
                symbol = clean_text(decode_text(sym_raw)) or None
            except (CliError, ValueError):
                symbol = None
        dec = None
        if isinstance(dec_raw, str):
            try:
                w = words(dec_raw, 1, "decimals()")
                dec = w[0] if w[0] <= 255 and len(w) == 1 else None
            except CliError:
                dec = None
        meta[a] = {"symbol": symbol, "decimals": dec, "label": symbol or short(a)}
    return meta, results[2 * len(addresses):]


def read_protocol(ctx, extra=()):
    a = ctx.args
    results = ctx.chain.read([ctx.chain.call(a.lens, encode_call("protocolState"))] + list(extra))
    state = decode_protocol_state(need(results[0], "RetainLens.protocolState()"))
    if state["escrow"] != a.escrow:
        ctx.warn(f"the lens {a.lens} reads escrow {state['escrow']}, not {a.escrow}")
    return state, results[1:]


def paged(ctx, name, total, decoder):
    reqs, start = [], 1
    while start <= total:
        size = min(PAGE, total - start + 1)
        reqs.append(ctx.chain.call(ctx.args.lens, encode_call(name, start, size)))
        start += size
    rows = []
    for raw in ctx.chain.read(reqs) if reqs else []:
        rows += decoder(need(raw, f"RetainLens.{name}()"))
    return rows


def live_doc(ctx):
    """live.json, or None with a note on stderr when it is off or unreadable."""
    if ctx.args.rpc_only:
        return None, "skipped (--rpc-only)"
    try:
        doc = ctx.data("live.json")
    except DataError as err:
        ctx.note(f"live.json unavailable: {err}")
        return None, str(err)
    if doc.get("chainId") not in (None, CHAIN_ID):
        ctx.note("live.json is for another chain; ignoring it")
        return None, "another chain"
    escrow = str(doc.get("escrow", "")).lower()
    if escrow and escrow != ctx.args.escrow:
        ctx.note("live.json describes another escrow; ignoring it")
        return None, "another escrow"
    return doc, None


def _int(value, default=None):
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,78}", value):
        return int(value)
    return default


# ---------------------------------------------------------------- status

def cmd_status(ctx):
    a = ctx.args
    ctx.chain.pin()
    state, (dec_raw,) = read_protocol(ctx, [ctx.chain.call(a.retain_token, encode_call("decimals"))])
    if state["cellImpl"] != a.cell_impl:
        ctx.warn(f"escrow cellImpl is {state['cellImpl']}, not {a.cell_impl}")
    if state["retainToken"] != a.retain_token:
        ctx.warn(f"escrow retainToken is {state['retainToken']}, not {a.retain_token}")
    retain_dec = maybe_uint(dec_raw)
    retain_dec = retain_dec if retain_dec is not None and retain_dec <= 255 else 18
    live, live_err = live_doc(ctx)
    summary = None
    if live is not None:
        s = live.get("offerSummary") if isinstance(live.get("offerSummary"), dict) else {}
        keys = ("totalCount", "openCount", "filledCount", "sealedLoans", "activeLoans", "repaidLoans",
                "defaultedLoans")
        summary = {"block": _int(live.get("block")), "timestamp": _int(live.get("timestamp"))}
        summary.update({k: _int(s.get(k)) for k in keys})
    ch = ctx.chain
    protocol = {k: (str(v) if k in ("retainPerHype", "lenderLineBond", "minOfferHype", "minBorrowHype") else v)
                for k, v in state.items()}
    doc = {"command": "status", "chainId": CHAIN_ID, "block": ch.info(), "lens": a.lens, "protocol": protocol,
           "live": summary, "liveError": live_err if summary is None else None, "warnings": ctx.warnings}
    per_hype = units(state["retainPerHype"], retain_dec)
    lines = [
        "retain status",
        f"  chain           Elysium {CHAIN_ID}",
        f"  block           {ch.number}  {utc(ch.timestamp)}",
        f"  escrow          {state['escrow']}",
        f"  lens            {a.lens}",
        f"  cell impl       {state['cellImpl']}",
        f"  $RETAIN         {state['retainToken']}",
        f"  token setter    {state['tokenSetter']}",
        f"  offers          {state['offerCount']}",
        f"  loans           {state['loanCount']}",
        f"  reserve lines   {state['refiLineCount']}",
        f"  reserve rate    {per_hype} $RETAIN deposited per HYPE reserved",
        f"  line bond       {units(state['lenderLineBond'], retain_dec)} $RETAIN",
        f"  min offer       {units(state['minOfferHype'], 18)} HYPE",
        f"  min borrow      {units(state['minBorrowHype'], 18)} HYPE",
        f"  max rate        {state['maxRateBps']} bps per term",
        f"  max reserve fee {state['maxCommitmentFeeBps']} bps",
    ]
    if summary is not None:
        lag_text = ""
        if summary["block"] is not None and summary["timestamp"] is not None:
            behind = max(0, ch.timestamp - summary["timestamp"])
            lag_text = f", {max(0, ch.number - summary['block'])} blocks / {age(behind)} behind block {ch.number}"
        when = utc(summary["timestamp"]) if summary["timestamp"] is not None else "time unknown"
        lines += [
            "",
            f"live.json  block {summary['block']} ({when}{lag_text})",
            f"  offers          {summary['totalCount']} total, {summary['openCount']} open, "
            f"{summary['filledCount']} filled",
            f"  loans           {summary['sealedLoans']} sealed, {summary['activeLoans']} active, "
            f"{summary['repaidLoans']} repaid, {summary['defaultedLoans']} defaulted",
        ]
    else:
        lines += ["", f"live.json  not shown ({live_err})"]
    lines += [f"WARNING: {w}" for w in ctx.warnings]
    return 0, doc, lines


# ---------------------------------------------------------------- offers

def offer_state(offer, filled, live_ok):
    if offer["available"] >= offer["minBorrowHype"]:
        return "OPEN"
    if live_ok:
        if offer["id"] in filled:
            return "FILLED"
        if offer["available"] == 0:
            return "CANCELLED"
    return "CLOSED"


def match_token(meta, token):
    if re.fullmatch(r"0x[0-9a-fA-F]{40}", token):
        address = normalize_address(token)
        return [address] if address in meta else []
    want = token.lower()
    return [a for a, m in meta.items() if m["symbol"] and m["symbol"].lower() == want]


def cmd_offers(ctx):
    a = ctx.args
    ctx.chain.pin()
    state, _ = read_protocol(ctx)
    rows = paged(ctx, "getOffers", state["offerCount"], decode_offer_rows)
    meta, _ = token_meta(ctx, [r["collateral"] for r in rows]) if rows else ({}, [])
    live, _err = live_doc(ctx)
    filled = {}
    if live is not None:
        for f in live.get("filledOffers") or []:
            if isinstance(f, dict) and _int(f.get("id")) is not None:
                filled[_int(f.get("id"))] = _int(f.get("loansSealed"), 0)
    for r in rows:
        r["state"] = offer_state(r, filled, live is not None)
    if a.token:
        hits = match_token(meta, a.token)
        if not hits:
            raise CliError(f"no offer at block {ctx.chain.number} uses collateral {a.token!r}")
        rows = [r for r in rows if r["collateral"] in hits]
    shown = rows if a.all else [r for r in rows if r["state"] == "OPEN"]
    ch = ctx.chain
    out_rows = []
    for r in shown:
        m = meta[r["collateral"]]
        price = per_token(r["hypePerToken"], m["decimals"])
        item = {"id": r["id"], "state": r["state"], "lender": r["lender"], "collateral": r["collateral"],
                "symbol": m["symbol"], "decimals": m["decimals"], "termDays": r["termDays"],
                "rateBps": r["rateBps"], "ratePerTerm": pct(decimal.Decimal(r["rateBps"]) / 10000),
                "hypePerToken": str(r["hypePerToken"]),
                "hypePerWholeToken": sig_digits(price, 18) if price is not None else None,
                "available": str(r["available"]), "minBorrowHype": str(r["minBorrowHype"]),
                "lendUrl": f"{a.site_url}/#lend?token={urllib.parse.quote(m['symbol'] or r['collateral'], safe='$')}"}
        if r["state"] == "FILLED":
            item["loansSealed"] = filled.get(r["id"])
        out_rows.append(item)
    doc = {"command": "offers", "chainId": CHAIN_ID, "block": ch.info(), "offerCount": state["offerCount"],
           "filter": {"all": bool(a.all), "token": a.token}, "liveJson": live is not None,
           "offers": out_rows, "warnings": ctx.warnings}
    addr = (lambda x: x) if a.wide else short
    head = ["ID", "STATE", "TOKEN", "HYPE/TOKEN", "TERM", "RATE", "AVAILABLE", "MIN BORROW", "LENDER"]
    body = []
    for o in out_rows:
        state_text = o["state"]
        if o["state"] == "FILLED":
            state_text += f" ({o['loansSealed']} loan{'' if o['loansSealed'] == 1 else 's'})"
        price = sig_digits(decimal.Decimal(o["hypePerWholeToken"]), 8) if o["hypePerWholeToken"] else "?"
        body.append([o["id"], state_text, meta[o["collateral"]]["label"], price, f"{o['termDays']}d",
                     f"{o['rateBps']} bps ({o['ratePerTerm']})", hype(int(o["available"])),
                     hype(int(o["minBorrowHype"])), addr(o["lender"])])
    scope = "all offers" if a.all else "open offers"
    lines = [f"retain {scope} | {block_line(ch)}"]
    if body:
        lines += table(head, body, right={0, 3, 6, 7})
        lines.append("HYPE amounts to 6 decimals; RATE is for one term.")
    elif state["offerCount"] == 0:
        lines.append("No offers yet.")
    else:
        lines.append("No open offers. Add --all to list every offer.")
    if live is None and a.all:
        lines.append("(live.json not read: closed offers are not split into FILLED and CANCELLED)")
    lines += [f"WARNING: {w}" for w in ctx.warnings]
    return 0, doc, lines


# ---------------------------------------------------------------- loans

def loan_view(row, meta, now, site):
    loan, m = row["loan"], meta[row["loan"]["collateral"]]
    status = STATUS[loan["status"]]
    matured = loan["maturity"] <= now
    shown = "MATURED" if status == "ACTIVE" and matured else status
    left = ("MATURED" if matured else remaining(loan["maturity"] - now)) if status == "ACTIVE" else "-"
    return {"id": row["id"], "status": shown, "onChainStatus": status, "collateral": loan["collateral"],
            "symbol": m["symbol"], "decimals": m["decimals"], "count": str(loan["count"]),
            "countHuman": units(loan["count"], m["decimals"]), "repayAmount": str(loan["repayAmount"]),
            "maturity": loan["maturity"], "maturityUtc": utc_minutes(loan["maturity"]), "remaining": left,
            "rc": row["rc"], "cell": loan["cell"], "borrower": loan["borrower"], "lender": loan["lender"],
            "reservation": {k: (str(v) if isinstance(v, int) and not isinstance(v, bool) and k != "lineId" else v)
                            for k, v in row["reservation"].items()},
            "receipt": f"{site}/#loan/{row['id']}"}


def cmd_loans(ctx):
    a = ctx.args
    ctx.chain.pin()
    state, _ = read_protocol(ctx)
    total = state["loanCount"]
    if a.id is not None:
        if a.id > total:
            raise CliError(f"loan {a.id} does not exist (loanCount {total} at block {ctx.chain.number})")
        (raw,) = ctx.chain.read([ctx.chain.call(a.lens, encode_call("getLoans", a.id, 1))])
        rows = decode_loan_rows(need(raw, "RetainLens.getLoans()"))
        if not rows or rows[0]["loan"]["status"] == 0:
            raise CliError(f"loan {a.id} does not exist")
    else:
        rows = paged(ctx, "getLoans", total, decode_loan_rows)
    if a.active:
        rows = [r for r in rows if r["loan"]["status"] == 1]
    meta, _ = token_meta(ctx, [r["loan"]["collateral"] for r in rows]) if rows else ({}, [])
    ch = ctx.chain
    views = [loan_view(r, meta, ch.timestamp, a.site_url) for r in rows]
    doc = {"command": "loans", "chainId": CHAIN_ID, "block": ch.info(), "loanCount": total,
           "filter": {"active": bool(a.active), "id": a.id}, "loans": views, "warnings": ctx.warnings}
    lines = [f"retain loans | {block_line(ch)}"]
    if a.id is not None and views:
        v = views[0]
        res = rows[0]["reservation"]
        lines += [
            f"  loan         {v['id']}  {v['status']}",
            f"  collateral   {v['collateral']}  ({meta[v['collateral']]['label']})",
            f"  count        {v['countHuman']} ({v['count']} base units)",
            f"  repay (K)    {hype(int(v['repayAmount']))} HYPE ({v['repayAmount']} wei)",
            f"  maturity     {utc(v['maturity'])}  ({v['remaining']})",
            f"  rc           {v['rc']}" + (f"  (reserve line {res['lineId']} locked)" if res["lineId"] else ""),
            f"  cell         {v['cell']}",
            f"  borrower     {v['borrower']}",
            f"  lender       {v['lender']}",
            f"  receipt      {v['receipt']}",
        ]
    elif views:
        addr = (lambda x: x) if a.wide else short
        head = ["ID", "STATUS", "TOKEN", "COUNT", "REPAY HYPE", "MATURITY UTC", "REMAINING", "RC", "CELL",
                "BORROWER", "LENDER", "RECEIPT"]
        body = [[v["id"], v["status"], meta[v["collateral"]]["label"], v["countHuman"],
                 hype(int(v["repayAmount"])), v["maturityUtc"], v["remaining"], v["rc"], addr(v["cell"]),
                 addr(v["borrower"]), addr(v["lender"]), v["receipt"]] for v in views]
        lines += table(head, body, right={0, 3, 4, 7})
        if not a.wide:
            lines.append("Full addresses: --wide, --id N or --json.")
    else:
        lines.append("No active loans." if a.active else "No loans yet.")
    lines += [f"WARNING: {w}" for w in ctx.warnings]
    return 0, doc, lines


# ---------------------------------------------------------------- verify

def cell_runtime(impl):
    code = CELL_PREFIX + normalize_address(impl)[2:] + CELL_SUFFIX
    if len(code) != 90:
        raise CliError("internal: cell runtime is not 45 bytes")
    return "0x" + code


def cmd_verify(ctx):
    a = ctx.args
    ch = ctx.chain.pin()
    loan_raw, impl_raw = ch.read([ch.call(a.escrow, encode_call("loans", a.loan_id)),
                                  ch.call(a.escrow, encode_call("cellImpl"))])
    loan = decode_loan(words(need(loan_raw, f"RetainEscrow.loans({a.loan_id})"), 8))
    checks = []

    def finish(extra_lines, facts):
        failed = [c for c in checks if not c["ok"]]
        reason = "; ".join(c["detail"] for c in failed) if failed else None
        doc = {"command": "verify", "chainId": CHAIN_ID, "block": ch.info(), "loanId": a.loan_id,
               "loan": facts, "checks": checks, "pass": not failed, "reason": reason, "warnings": ctx.warnings}
        lines = [f"verify loan {a.loan_id} | {block_line(ch)}"] + extra_lines
        lines += [f"  [{'ok' if c['ok'] else 'FAIL'}] {c['check']}: {c['detail']}" for c in checks]
        lines.append("PASS" if not failed else f"FAIL: {reason}")
        return (0 if not failed else 1), doc, lines

    if loan["status"] == 0:
        checks.append({"check": "loan exists", "ok": False, "detail": f"loan {a.loan_id} does not exist"})
        return finish([], None)
    impl = as_address(words(need(impl_raw, "RetainEscrow.cellImpl()"), 1)[0])
    checks.append({"check": "escrow.cellImpl()", "ok": impl == a.cell_impl,
                   "detail": f"{impl}" + ("" if impl == a.cell_impl else f" is not the expected {a.cell_impl}")})
    expected = cell_runtime(a.cell_impl)
    meta, (code_raw, bal_raw) = token_meta(ctx, [loan["collateral"]], [
        ch.code(loan["cell"]), ch.call(loan["collateral"], encode_call("balanceOf", loan["cell"]))])
    m = meta[loan["collateral"]]
    code = code_raw.lower() if isinstance(code_raw, str) else None
    size = (len(code) - 2) // 2 if code else 0
    if code == expected:
        checks.append({"check": "cell runtime", "ok": True,
                       "detail": f"45 bytes, EIP-1167 proxy to {a.cell_impl}, exact match"})
    else:
        why = ("eth_getCode failed" if code is None
               else f"{size} bytes that are not the 45-byte EIP-1167 proxy to {a.cell_impl}")
        checks.append({"check": "cell runtime", "ok": False, "detail": f"cell {loan['cell']} holds {why}"})
    balance = None
    if isinstance(bal_raw, str):
        try:
            balance = words(bal_raw, 1, "balanceOf()")[0]
        except CliError:
            balance = None
    if loan["status"] == 1:
        if balance is None:
            checks.append({"check": "sealed balance", "ok": False, "detail": "balanceOf(cell) failed"})
        else:
            ok = balance >= loan["count"]
            checks.append({"check": "sealed balance", "ok": ok,
                           "detail": f"cell holds {units(balance, m['decimals'])} {m['label']}, count "
                                     f"{units(loan['count'], m['decimals'])}" + ("" if ok else " (short)")})
    facts = {"status": STATUS[loan["status"]], "borrower": loan["borrower"], "lender": loan["lender"],
             "collateral": loan["collateral"], "symbol": m["symbol"], "decimals": m["decimals"],
             "cell": loan["cell"], "cellCodeBytes": size, "count": str(loan["count"]),
             "cellBalance": str(balance) if balance is not None else None,
             "repayAmount": str(loan["repayAmount"]), "maturity": loan["maturity"],
             "maturityUtc": utc(loan["maturity"]), "receipt": f"{a.site_url}/#loan/{a.loan_id}"}
    bal_text = "unreadable"
    if balance is not None:
        bal_text = f"{units(balance, m['decimals'])} {m['label']} ({balance} base units)"
    lines = [
        f"  status       {facts['status']}" + ("" if loan["status"] == 1 else " (ended: the cell may be empty)"),
        f"  borrower     {loan['borrower']}",
        f"  lender       {loan['lender']}",
        f"  collateral   {loan['collateral']} ({m['label']}, decimals {m['decimals']})",
        f"  cell         {loan['cell']} ({size} bytes)",
        f"  count        {units(loan['count'], m['decimals'])} {m['label']} ({loan['count']} base units)",
        f"  balance      {bal_text}",
        f"  repay (K)    {hype(loan['repayAmount'])} HYPE ({loan['repayAmount']} wei)",
        f"  maturity     {utc(loan['maturity'])}",
        f"  receipt      {facts['receipt']}",
    ]
    return finish(lines, facts)


# ---------------------------------------------------------------- quote-lender

def repay_amount(principal, rate_bps):
    """K = principal + ceil(principal * rateBps / 10000), as the escrow computes it."""
    return principal + -(-principal * rate_bps // 10000)


def decode_path(h1):
    """Hourly closes from a site_data path: base64 Int16 LE triplets (dlog2*4096, lo, hi) from l0."""
    if not isinstance(h1, dict):
        raise ValueError("no path")
    t0, dt, acc, packed = h1.get("t0"), h1.get("dt"), h1.get("l0"), h1.get("d")
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (t0, dt, acc)) or dt <= 0:
        raise ValueError("bad path header")
    raw = base64.b64decode(packed, validate=True)
    closes = []
    for i in range(len(raw) // 6):
        delta, _lo, _hi = struct.unpack_from("<3h", raw, 6 * i)
        acc += delta
        closes.append(2.0 ** (acc / 4096))
    return t0, dt, closes


def history(h1, days, rk, window_days=HISTORY_DAYS):
    """Of every start in the last `window_days` of closes, how many ended one term later below rk."""
    t0, dt, closes = decode_path(h1)
    keep = window_days * DAY // dt + 1
    if len(closes) > keep:
        cut = len(closes) - keep
        closes, t0 = closes[cut:], t0 + cut * dt
    step = math.floor(days * DAY / dt + 0.5)
    n = len(closes) - step
    below = sum(1 for i in range(max(0, n)) if closes[i + step] / closes[i] < rk)
    return {"windowDays": window_days, "from": t0, "to": t0 + (len(closes) - 1) * dt if closes else t0,
            "dt": dt, "closes": len(closes), "step": step, "starts": max(0, n), "endedBelowK": below,
            "share": (below / n) if n > 0 else None}


def lender_quote(px_h, dec, ltv, size, days, rate_bps, dd7=None, h1=None):
    """Exact lender quote. px_h is HYPE per whole token; ltv and size are Decimals."""
    D = decimal.Decimal
    with decimal.localcontext(DEC):
        px = D(repr(px_h)) if isinstance(px_h, float) else D(px_h)
        if not px.is_finite() or px <= 0:
            raise CliError("no usable price for this token")
        hpt = int((D(ltv) * px * D(10) ** (36 - dec)).to_integral_value(decimal.ROUND_FLOOR))
        if hpt <= 0:
            raise CliError("hypePerToken rounds to 0 at this price and LTV")
        amount = int((D(size) * D(10) ** 18).to_integral_value(decimal.ROUND_FLOOR))
        count = amount * WAD // hpt
        if count == 0:
            raise CliError("the offer is too small to cover one base unit at this price")
        principal = count * hpt // WAD
        k = repay_amount(principal, rate_bps)
        count_h = D(count) / D(10) ** dec
        value0 = count_h * px
        rk = (D(k) / D(WAD)) / value0
        margin = 1 - rk
        scenarios = []
        for chg in SCENARIOS:
            v_t = value0 * (1 + D(chg))
            v_wei = int((v_t * D(WAD)).to_integral_value(decimal.ROUND_FLOOR))
            repaid = v_wei >= k
            held = k if repaid else v_wei
            scenarios.append({"priceChange": chg, "countValue": str(v_wei),
                              "outcome": "borrower repays K" if repaid else "lender claims the count",
                              "lenderHolds": str(held), "net": str(held - principal)})
    quote = {"hypePerToken": hpt, "hypePerWholeToken": D(hpt) * D(10) ** dec / D(10) ** 36, "amount": amount,
             "count": count, "countHuman": units(count, dec), "principal": principal, "repayAmount": k,
             "countValueNow": value0, "rk": rk, "margin": margin, "scenarios": scenarios, "dd7": dd7,
             "history": None}
    if dd7 is not None:
        quote["deeper"] = "worst 7-day drop" if -D(repr(float(dd7))) > margin else "your margin"
    if h1 is not None:
        try:
            quote["history"] = history(h1, days, float(rk))
        except (ValueError, TypeError, binascii.Error, struct.error):
            quote["history"] = None
    return quote


def find_token(tokens, wanted):
    tokens = [t for t in tokens if isinstance(t, dict) and isinstance(t.get("a"), str)]
    if re.fullmatch(r"0x[0-9a-fA-F]{40}", wanted):
        hits = [t for t in tokens if t["a"].lower() == wanted.lower()]
    else:
        hits = [t for t in tokens if isinstance(t.get("s"), str) and t["s"].lower() == wanted.lower()]
    if not hits:
        return None
    return max(hits, key=lambda t: t.get("liq") if isinstance(t.get("liq"), (int, float)) else -1)


def cmd_quote_lender(ctx):
    a = ctx.args
    if a.rpc_only:
        raise CliError("quote-lender needs site_data.json from the data URL; it cannot run with --rpc-only")
    ch = ctx.chain
    try:
        ch.pin()
    except CliError as err:
        ctx.warn(f"could not read the chain ({err}); using site_data.json decimals")
    site = ctx.data("site_data.json")
    tok = find_token(site.get("tokens") or [], a.token)
    if tok is None:
        raise CliError(f"no token {a.token!r} in site_data.json")
    try:
        address = normalize_address(tok["a"].lower())
    except ValueError:
        raise CliError(f"site_data.json lists a malformed address for {a.token!r}")
    px = tok.get("pxH")
    if not isinstance(px, (int, float)) or isinstance(px, bool) or not px > 0 or not math.isfinite(px):
        raise CliError(f"site_data.json has no HYPE price for {a.token}")
    site_dec = tok.get("dec") if isinstance(tok.get("dec"), int) else None
    dec, chain_dec, symbol = site_dec, None, clean_text(tok.get("s") or short(address))
    if ch.tag is not None:
        try:
            meta, _ = token_meta(ctx, [address])
            chain_dec = meta[address]["decimals"]
            if chain_dec is None:
                ctx.warn("decimals() failed on chain; using site_data.json decimals")
        except CliError as err:
            ctx.warn(f"could not confirm decimals on chain ({err}); using site_data.json decimals")
    if chain_dec is not None:
        if site_dec is not None and site_dec != chain_dec:
            ctx.warn(f"site_data.json says {site_dec} decimals, the token says {chain_dec}; using {chain_dec}")
        dec = chain_dec
    if dec is None:
        raise CliError("token decimals unknown")
    dd7 = tok.get("dd7")
    dd7 = dd7 if isinstance(dd7, (int, float)) and not isinstance(dd7, bool) and math.isfinite(dd7) else None
    q = lender_quote(px, dec, a.ltv, a.size_hype, a.days, a.rate_bps, dd7, tok.get("h1"))
    if tok.get("h1") is not None and q["history"] is None:
        ctx.warn("the hourly path in site_data.json could not be read")
    if q["principal"] < MIN_BORROW_HYPE:
        ctx.warn("a full fill would borrow less than the 0.01 HYPE minimum")
    asof = site.get("asof") if isinstance(site.get("asof"), dict) else {}
    lend_url = f"{a.site_url}/#lend?token={urllib.parse.quote(symbol, safe='$')}"
    follow = (f"python3 {CLI_PATH} build-tx create-offer --collateral {address} --hype-per-token-wei "
              f"{q['hypePerToken']} --term-days {a.days} --rate-bps {a.rate_bps} --min-borrow-wei "
              f"{MIN_BORROW_HYPE} --amount-wei {q['amount']}")
    h = q["history"]
    doc = {
        "command": "quote-lender", "chainId": CHAIN_ID, "block": ch.info(),
        "priceSnapshot": {"block": _int(asof.get("block")), "timestamp": _int(asof.get("t")),
                          "utc": utc(asof["t"]) if _int(asof.get("t")) is not None else None},
        "token": {"address": address, "symbol": symbol, "decimals": dec, "decimalsOnChain": chain_dec,
                  "pxH": repr(float(px)), "dd7": dd7},
        "inputs": {"ltv": str(a.ltv), "days": a.days, "rateBps": a.rate_bps, "sizeHype": str(a.size_hype)},
        "hypePerToken": str(q["hypePerToken"]), "hypePerWholeToken": sig_digits(q["hypePerWholeToken"], 18),
        "amount": str(q["amount"]), "count": str(q["count"]), "countHuman": q["countHuman"],
        "principal": str(q["principal"]), "repayAmount": str(q["repayAmount"]),
        "breakEvenPriceRatio": float(q["rk"]), "margin": float(q["margin"]),
        "deeper": q.get("deeper"), "history": h, "scenarios": q["scenarios"],
        "followUp": {"command": follow, "lendUrl": lend_url}, "warnings": ctx.warnings,
    }
    rate_pct = pct(decimal.Decimal(a.rate_bps) / 10000)
    lines = [f"quote-lender {symbol} ({address})"]
    snap = doc["priceSnapshot"]
    when = f", block {snap['block']}, {snap['utc']}" if snap["utc"] else ""
    lines.append(f"  price         {sig_digits(decimal.Decimal(repr(float(px))), 10)} HYPE per {symbol} "
                 f"(site data{when})")
    if ch.timestamp is not None:
        lines.append(f"  chain         {block_line(ch)}; decimals {dec}"
                     + (" confirmed on chain" if chain_dec is not None else ""))
    lines += [
        f"  terms         LTV {pct(a.ltv)} | {a.days} days | {a.rate_bps} bps ({rate_pct} for the term) | "
        f"size {hype(q['amount'])} HYPE",
        f"  hypePerToken  {q['hypePerToken']} wei ({sig_digits(q['hypePerWholeToken'], 10)} HYPE per {symbol})",
        f"  covers        {q['countHuman']} {symbol} ({q['count']} base units)",
        f"  principal     {hype(q['principal'])} HYPE",
        f"  K (repay)     {hype(q['repayAmount'])} HYPE",
        f"  break-even    price ratio {float(q['rk']):.4f} at maturity: the price can fall "
        f"{pct(q['margin'])} before the count is worth less than K",
    ]
    if dd7 is not None:
        drop = pct(-decimal.Decimal(repr(float(dd7))))
        if q["deeper"] == "worst 7-day drop":
            lines.append(f"  worst drop    the worst 7-day drop on record ({drop}) is deeper than your "
                         f"{pct(q['margin'])} margin")
        else:
            lines.append(f"  worst drop    your {pct(q['margin'])} margin is deeper than the worst 7-day drop "
                         f"on record ({drop})")
    else:
        lines.append("  worst drop    no 7-day drop on record for this token")
    if h and h["starts"]:
        lines.append(f"  history       last {h['windowDays']} days ({utc_minutes(h['from'])} to "
                     f"{utc_minutes(h['to'])}): {h['endedBelowK']} of {h['starts']} {a.days}-day starts "
                     f"ended below K ({pct(h['share'], 1)})")
    else:
        lines.append(f"  history       not enough hourly closes for a {a.days}-day term")
    head = ["PRICE AT MATURITY", "COUNT VALUE", "OUTCOME", "LENDER HOLDS", "NET VS PRINCIPAL"]
    body = [[("+0%" if s["priceChange"] == "0" else pct(decimal.Decimal(s["priceChange"]), 0)),
             hype(int(s["countValue"])), s["outcome"], hype(int(s["lenderHolds"])), signed_hype(int(s["net"]))]
            for s in q["scenarios"]]
    lines += [""] + ["  " + x for x in table(head, body, right={0, 1, 3, 4})]
    lines += [f"WARNING: {w}" for w in ctx.warnings]
    lines += ["", "Next, build the unsigned offer and sign it with your own wallet:", "  " + follow,
              f"Lend page: {lend_url}"]
    return 0, doc, lines


# ---------------------------------------------------------------- build-tx

OFFLINE_ACTIONS = ("create-offer", "cancel-offer", "claim-default", "borrow")


class Builder:
    def __init__(self, ctx):
        self.ctx = ctx
        self.args = ctx.args
        self.txs = []
        self.checks = []
        self.quote = None
        self.facts = {}
        self.gas = GAS_FLOOR

    def add(self, what, to, name, values, value=0):
        sig = SIG[name]
        data = encode_call(name, *values)
        kinds = arg_types(sig)
        args = [{"name": n, "type": k, "value": (v if k == "address" else str(v))}
                for n, k, v in zip(PARAMS[name], kinds, values)]
        parts = ["cast", "send", to, "'" + sig + "'"] + [str(v) for v in values]
        if value:
            parts += ["--value", str(value)]
        parts += ["--rpc-url", shlex.quote(self.args.rpc_url), "--gas-price", str(self.gas),
                  "--priority-gas-price", "0", "--" + self.args.signer]
        self.txs.append({"step": len(self.txs) + 1, "what": what, "to": to, "value": str(value), "data": data,
                         "signature": sig, "args": args, "cast": " ".join(parts)})
        return len(self.txs)

    def check(self, name, ok, detail):
        self.checks.append({"check": name, "ok": ok, "detail": detail})
        if ok is False:
            self.ctx.warn(f"{name}: {detail}")

    def sim_result(self, name, raw):
        if isinstance(raw, RpcError):
            data = revert_data(raw)
            self.check(name, False, f"would revert: {decode_revert(data)}" if data else f"would fail: {raw}")
        else:
            self.check(name, True, "eth_call succeeds at the pinned block")


def read_offer(ctx, offer_id, extra=()):
    ch = ctx.chain
    results = ch.read([ch.call(ctx.args.escrow, encode_call("offers", offer_id))] + list(extra))
    offer = decode_offer(words(need(results[0], f"RetainEscrow.offers({offer_id})"), 7))
    if offer["lender"] == "0x" + "0" * 40:
        raise CliError(f"offer {offer_id} does not exist")
    offer["id"] = offer_id
    return offer, results[1:]


def read_loan(ctx, loan_id, extra=()):
    ch = ctx.chain
    results = ch.read([ch.call(ctx.args.escrow, encode_call("loans", loan_id))] + list(extra))
    loan = decode_loan(words(need(results[0], f"RetainEscrow.loans({loan_id})"), 8))
    if loan["status"] == 0:
        raise CliError(f"loan {loan_id} does not exist")
    return loan, results[1:]


def loan_rules(b, loan, loan_id, now, who, role):
    """Warnings shared by repay, claim-default and the roll actions."""
    if loan["status"] != 1:
        b.ctx.warn(f"loan {loan_id} is {STATUS[loan['status']]}, not ACTIVE (LoanNotActive)")
    if who and who != loan[role]:
        b.ctx.warn(f"--from {who} is not the loan's {role} {loan[role]} (Unauthorized)")


def build_create_offer(b):
    a, ctx = b.args, b.ctx
    if a.amount_wei < MIN_OFFER_HYPE:
        ctx.warn("--amount-wei is below the 0.01 HYPE minimum offer (InvalidTerms)")
    if a.min_borrow_wei < MIN_BORROW_HYPE:
        ctx.warn("--min-borrow-wei is below the 0.01 HYPE minimum (InvalidTerms)")
    if a.hype_per_token_wei == 0:
        ctx.warn("--hype-per-token-wei is 0 (InvalidTerms)")
    if a.term_days not in TERM_DAYS:
        ctx.warn(f"--term-days {a.term_days} is not 3, 7 or 14 (InvalidTerms)")
    if a.rate_bps > MAX_RATE_BPS:
        ctx.warn(f"--rate-bps {a.rate_bps} is above {MAX_RATE_BPS} (InvalidTerms)")
    if a.min_borrow_wei > a.amount_wei:
        ctx.warn("--min-borrow-wei is above --amount-wei, so no borrow can fit this offer")
    values = [a.collateral, a.hype_per_token_wei, a.term_days, a.rate_bps, a.min_borrow_wei]
    label = short(a.collateral)
    if not a.offline:
        ch = ctx.chain
        extra = [ch.code(a.collateral)]
        if a.sender:
            extra.append(ch.call(a.escrow, encode_call("createOffer", *values), a.sender, a.amount_wei))
        meta, rest = token_meta(ctx, [a.collateral], extra)
        b.gas = ch.gas_price()
        m = meta[a.collateral]
        label = m["label"]
        code = rest[0]
        if isinstance(code, str) and code in ("0x", "0x0"):
            ctx.warn(f"collateral {a.collateral} has no code at block {ch.number} (InvalidTerms)")
        price = per_token(a.hype_per_token_wei, m["decimals"])
        if price is not None:
            covered = a.amount_wei * WAD // a.hype_per_token_wei if a.hype_per_token_wei else 0
            b.facts = {"hypePerWholeToken": sig_digits(price, 18), "coversCount": str(covered),
                       "coversHuman": units(covered, m["decimals"]), "symbol": m["symbol"]}
        if a.sender:
            b.sim_result("simulate step 1 (createOffer)", rest[1])
    b.add(f"Post an offer: lend up to {hype(a.amount_wei)} HYPE against {label}, {a.term_days} days at "
          f"{a.rate_bps} bps.", a.escrow, "createOffer", values, a.amount_wei)


def build_borrow(b):
    a, ctx = b.args, b.ctx
    collateral, label, dec = a.collateral, short(a.collateral) if a.collateral else None, None
    if not a.offline:
        ch = ctx.chain
        offer, (quote_raw,) = read_offer(ctx, a.offer_id, [
            ch.call(a.lens, encode_call("quoteBorrow", a.offer_id, a.count_wei))])
        b.gas = ch.gas_price()
        if a.collateral and a.collateral != offer["collateral"]:
            raise CliError(f"--collateral {a.collateral} is not offer {a.offer_id}'s collateral {offer['collateral']}")
        collateral = offer["collateral"]
        quote = decode_quote_borrow(need(quote_raw, "RetainLens.quoteBorrow()"))
        b.quote = {"source": "RetainLens.quoteBorrow", "valid": quote["valid"], "principal": str(quote["principal"]),
                   "repayAmount": str(quote["repayAmount"]), "maturityIfNow": quote["maturityIfNow"],
                   "maturityIfNowUtc": utc(quote["maturityIfNow"])}
        extra = []
        if a.sender:
            extra = [ch.call(collateral, encode_call("balanceOf", a.sender)),
                     ch.call(collateral, encode_call("allowance", a.sender, a.escrow)),
                     ch.call(collateral, encode_call("approve", a.escrow, a.count_wei), a.sender),
                     ch.call(a.escrow, encode_call("borrow", a.offer_id, a.count_wei, a.min_principal_wei), a.sender)]
        meta, rest = token_meta(ctx, [collateral], extra)
        m = meta[collateral]
        label, dec = m["label"], m["decimals"]
        principal = a.count_wei * offer["hypePerToken"] // WAD
        b.facts = {"offer": {"id": a.offer_id, "lender": offer["lender"], "collateral": collateral,
                             "symbol": m["symbol"], "termDays": offer["termDays"], "rateBps": offer["rateBps"],
                             "hypePerToken": str(offer["hypePerToken"]), "minBorrowHype": str(offer["minBorrowHype"]),
                             "available": str(offer["available"])}}
        if offer["available"] < offer["minBorrowHype"]:
            ctx.warn(f"offer {a.offer_id} is closed: available {hype(offer['available'])} HYPE is below its "
                     f"{hype(offer['minBorrowHype'])} HYPE minimum")
        if principal == 0 or principal > offer["available"]:
            ctx.warn(f"principal {hype(principal)} HYPE does not fit the {hype(offer['available'])} HYPE available "
                     f"(InsufficientLiquidity)")
        if principal < offer["minBorrowHype"]:
            ctx.warn(f"principal {hype(principal)} HYPE is below the offer minimum (PrincipalBelowMinimum)")
        if principal < a.min_principal_wei:
            ctx.warn(f"principal {hype(principal)} HYPE is below your --min-principal-wei (PrincipalBelowMinimum)")
        if not quote["valid"] and not ctx.warnings:
            ctx.warn("RetainLens.quoteBorrow reports this borrow as not valid")
        if a.sender:
            bal, allowance = maybe_uint(rest[0]), maybe_uint(rest[1])
            if bal is None:
                b.check("collateral balance", None, "balanceOf failed")
            else:
                b.check("collateral balance", bal >= a.count_wei, f"{units(bal, dec)} {label} held, "
                        f"{units(a.count_wei, dec)} needed")
            b.sim_result("simulate step 1 (approve)", rest[2])
            if allowance is not None and allowance >= a.count_wei:
                b.check("allowance", True, "already covers the count; step 1 can be skipped")
                b.sim_result("simulate step 2 (borrow)", rest[3])
            else:
                b.check("simulate step 2 (borrow)", None, "needs the step 1 approval on chain first")
    count_text = f"{units(a.count_wei, dec)} {label}" if dec is not None else f"{a.count_wei} base units of {label}"
    b.add(f"Let the escrow pull {count_text} into the new loan cell.", collateral, "approve",
          [a.escrow, a.count_wei])
    b.add(f"Borrow from offer {a.offer_id}: seal {count_text} in a new cell and receive the principal.",
          a.escrow, "borrow", [a.offer_id, a.count_wei, a.min_principal_wei])


def build_repay(b):
    a, ctx = b.args, b.ctx
    ch = ctx.chain
    loan, _ = read_loan(ctx, a.loan_id)
    b.gas = ch.gas_price()
    loan_rules(b, loan, a.loan_id, ch.timestamp, a.sender, "borrower")
    if loan["status"] == 1 and ch.timestamp >= loan["maturity"]:
        ctx.warn(f"loan {a.loan_id} matured at {utc(loan['maturity'])}; repay reverts (LoanMatured)")
    b.facts = {"loan": {"id": a.loan_id, "status": STATUS[loan["status"]], "borrower": loan["borrower"],
                        "repayAmount": str(loan["repayAmount"]), "maturity": loan["maturity"],
                        "maturityUtc": utc(loan["maturity"])}}
    if a.sender:
        (sim,) = ch.read([ch.call(a.escrow, encode_call("repay", a.loan_id), a.sender, loan["repayAmount"])])
        b.sim_result("simulate step 1 (repay)", sim)
    b.add(f"Repay loan {a.loan_id}: send exactly K = {hype(loan['repayAmount'])} HYPE before "
          f"{utc_minutes(loan['maturity'])}; the sealed count returns to the borrower.",
          a.escrow, "repay", [a.loan_id], loan["repayAmount"])


def build_cancel_offer(b):
    a, ctx = b.args, b.ctx
    if not a.offline:
        ch = ctx.chain
        extra = [ch.call(a.escrow, encode_call("cancelOffer", a.offer_id), a.sender)] if a.sender else []
        offer, rest = read_offer(ctx, a.offer_id, extra)
        b.gas = ch.gas_price()
        if offer["available"] == 0:
            ctx.warn(f"offer {a.offer_id} has nothing left to cancel (InsufficientLiquidity)")
        if a.sender and a.sender != offer["lender"]:
            ctx.warn(f"--from {a.sender} is not offer {a.offer_id}'s lender {offer['lender']} (Unauthorized)")
        b.facts = {"offer": {"id": a.offer_id, "lender": offer["lender"], "available": str(offer["available"])}}
        if a.sender:
            b.sim_result("simulate step 1 (cancelOffer)", rest[0])
    b.add(f"Cancel offer {a.offer_id} and take back the HYPE still available in it.", a.escrow, "cancelOffer",
          [a.offer_id])


def build_claim_default(b):
    a, ctx = b.args, b.ctx
    if not a.offline:
        ch = ctx.chain
        extra = [ch.call(a.escrow, encode_call("claimDefault", a.loan_id), a.sender)] if a.sender else []
        loan, rest = read_loan(ctx, a.loan_id, extra)
        b.gas = ch.gas_price()
        loan_rules(b, loan, a.loan_id, ch.timestamp, a.sender, "lender")
        if loan["status"] == 1 and ch.timestamp < loan["maturity"]:
            ctx.warn(f"loan {a.loan_id} matures at {utc(loan['maturity'])} "
                     f"({remaining(loan['maturity'] - ch.timestamp)} left) (LoanNotMatured)")
        b.facts = {"loan": {"id": a.loan_id, "status": STATUS[loan["status"]], "lender": loan["lender"],
                            "maturity": loan["maturity"], "maturityUtc": utc(loan["maturity"])}}
        if a.sender:
            b.sim_result("simulate step 1 (claimDefault)", rest[0])
    b.add(f"Claim the sealed count of loan {a.loan_id} once it has matured unpaid.", a.escrow, "claimDefault",
          [a.loan_id])


def roll_reasons(loan, line, reservation, retain_token, now, quote):
    """Why reserveRoll would revert, from the same state the escrow checks."""
    out = []
    if retain_token == "0x" + "0" * 40:
        out.append("$RETAIN is not set on the escrow (RetainTokenNotSet)")
    if loan["status"] != 1:
        out.append(f"the loan is {STATUS[loan['status']]} (LoanNotActive)")
    elif now >= loan["maturity"]:
        out.append("the loan has matured (LoanMatured)")
    if reservation["lineId"] != 0:
        out.append(f"the loan already holds a reservation on line {reservation['lineId']} (AlreadyReserved)")
    if not line["active"]:
        out.append("the line is not active (LineInactive)")
    if line["collateral"] != loan["collateral"]:
        out.append("the line takes another collateral (CollateralMismatch)")
    if line["reserveExpiry"] > loan["maturity"] or now > line["reserveExpiry"]:
        out.append("the line's reserve window does not fit this loan (InvalidReserveExpiry)")
    if quote["reservedHype"] == 0 or quote["reservedHype"] > line["free"]:
        out.append("the line has too little free HYPE for this count (InsufficientLiquidity)")
    return out


def build_reserve_roll(b):
    a, ctx = b.args, b.ctx
    ch = ctx.chain
    loan, (res_raw, line_raw, quote_raw, token_raw) = read_loan(ctx, a.loan_id, [
        ch.call(a.escrow, encode_call("reservations", a.loan_id)),
        ch.call(a.lens, encode_call("getRefiLines", a.line_id, 1)),
        ch.call(a.lens, encode_call("quoteRoll", a.loan_id, a.line_id)),
        ch.call(a.escrow, encode_call("retainToken"))])
    b.gas = ch.gas_price()
    reservation = decode_reservation(words(need(res_raw, "RetainEscrow.reservations()"), 7))
    lines = decode_line_rows(need(line_raw, "RetainLens.getRefiLines()"))
    if not lines or lines[0]["id"] != a.line_id:
        raise CliError(f"reserve line {a.line_id} does not exist")
    line = lines[0]
    quote = decode_quote_roll(need(quote_raw, "RetainLens.quoteRoll()"))
    retain_token = as_address(words(need(token_raw, "RetainEscrow.retainToken()"), 1)[0])
    if retain_token not in ("0x" + "0" * 40, a.retain_token):
        ctx.warn(f"the escrow pulls $RETAIN from {retain_token}, not --retain-token {a.retain_token}")
    if a.sender and a.sender != loan["borrower"]:
        ctx.warn(f"--from {a.sender} is not the loan's borrower {loan['borrower']} (Unauthorized)")
    if not quote["reservable"]:
        reasons = roll_reasons(loan, line, reservation, retain_token, ch.timestamp, quote)
        ctx.warn("RetainLens.quoteRoll says this reservation is not possible now"
                 + (": " + "; ".join(reasons) if reasons else ""))
    b.quote = {"source": "RetainLens.quoteRoll", **{k: (str(v) if isinstance(v, int) and not isinstance(v, bool)
                                                         else v) for k, v in quote.items()}}
    extra = []
    if a.sender:
        extra = [ch.call(a.retain_token, encode_call("balanceOf", a.sender)),
                 ch.call(a.retain_token, encode_call("allowance", a.sender, a.escrow)),
                 ch.call(a.retain_token, encode_call("approve", a.escrow, quote["retainDeposit"]), a.sender),
                 ch.call(a.escrow, encode_call("reserveRoll", a.loan_id, a.line_id), a.sender,
                         quote["commitmentFee"])]
    meta, rest = token_meta(ctx, [a.retain_token], extra)
    rdec = meta[a.retain_token]["decimals"]
    deposit = (f"{units(quote['retainDeposit'], rdec)} $RETAIN" if rdec is not None
               else f"{quote['retainDeposit']} base units of $RETAIN")
    b.facts = {"loan": {"id": a.loan_id, "status": STATUS[loan["status"]], "borrower": loan["borrower"],
                        "repayAmount": str(loan["repayAmount"]), "maturityUtc": utc(loan["maturity"])},
               "line": {k: (str(v) if isinstance(v, int) and not isinstance(v, bool) and k not in
                            ("id", "refiInterestBps", "refiDuration", "commitmentFeeBps", "reserveExpiry") else v)
                        for k, v in line.items()}}
    if a.sender:
        bal, allowance = maybe_uint(rest[0]), maybe_uint(rest[1])
        if bal is not None:
            b.check("$RETAIN balance", bal >= quote["retainDeposit"], f"{units(bal, rdec)} held, "
                    f"{units(quote['retainDeposit'], rdec)} needed")
        b.sim_result("simulate step 1 (approve)", rest[2])
        if allowance is not None and allowance >= quote["retainDeposit"]:
            b.check("allowance", True, "already covers the deposit; step 1 can be skipped")
            b.sim_result("simulate step 2 (reserveRoll)", rest[3])
        else:
            b.check("simulate step 2 (reserveRoll)", None, "needs the step 1 approval on chain first")
    b.add(f"Let the escrow pull the {deposit} deposit; it comes back when the roll executes or the "
          f"reservation is released.", a.retain_token, "approve", [a.escrow, quote["retainDeposit"]])
    b.add(f"Reserve line {a.line_id} for loan {a.loan_id}: lock {hype(quote['reservedHype'])} HYPE and pay the "
          f"{hype(quote['commitmentFee'])} HYPE commitment fee.", a.escrow, "reserveRoll", [a.loan_id, a.line_id],
          quote["commitmentFee"])


def build_execute_roll(b):
    a, ctx = b.args, b.ctx
    ch = ctx.chain
    loan, (res_raw,) = read_loan(ctx, a.loan_id, [ch.call(a.escrow, encode_call("reservations", a.loan_id))])
    b.gas = ch.gas_price()
    reservation = decode_reservation(words(need(res_raw, "RetainEscrow.reservations()"), 7))
    if reservation["lineId"] == 0:
        ctx.warn(f"loan {a.loan_id} has no reservation, so executeReservedRoll would revert (NoReservation). "
                 f"Reserve a line first: build-tx reserve-roll --loan-id {a.loan_id} --line-id <id>")
        raise CliError(f"loan {a.loan_id} has no reservation")
    line_id = reservation["lineId"]
    quote_raw, line_raw = ch.read([ch.call(a.lens, encode_call("quoteRoll", a.loan_id, line_id)),
                                   ch.call(a.lens, encode_call("getRefiLines", line_id, 1))])
    quote = decode_quote_roll(need(quote_raw, "RetainLens.quoteRoll()"))
    loan_rules(b, loan, a.loan_id, ch.timestamp, a.sender, "borrower")
    if not quote["executable"]:
        why = []
        if loan["status"] == 1 and ch.timestamp >= loan["maturity"]:
            why.append("the loan has matured (LoanMatured)")
        rows = decode_line_rows(line_raw) if isinstance(line_raw, str) else []
        if rows and ch.timestamp > rows[0]["reserveExpiry"]:
            why.append("the reservation has expired (ReservationExpired)")
        ctx.warn("RetainLens.quoteRoll says the roll cannot execute now" + (": " + "; ".join(why) if why else ""))
    b.quote = {"source": "RetainLens.quoteRoll", "lineId": line_id,
               **{k: (str(v) if isinstance(v, int) and not isinstance(v, bool) else v) for k, v in quote.items()}}
    b.facts = {"loan": {"id": a.loan_id, "status": STATUS[loan["status"]], "borrower": loan["borrower"],
                        "repayAmount": str(loan["repayAmount"]), "maturityUtc": utc(loan["maturity"])},
               "reservation": {k: (str(v) if isinstance(v, int) and not isinstance(v, bool) and k != "lineId" else v)
                               for k, v in reservation.items()}}
    if a.sender:
        (sim,) = ch.read([ch.call(a.escrow, encode_call("executeReservedRoll", a.loan_id), a.sender, quote["topUp"])])
        b.sim_result("simulate step 1 (executeReservedRoll)", sim)
    b.add(f"Roll loan {a.loan_id} onto line {line_id}: pay the {hype(quote['topUp'])} HYPE top-up; the new K is "
          f"{hype(quote['newRepayAmount'])} HYPE and the $RETAIN deposit returns.", a.escrow, "executeReservedRoll",
          [a.loan_id], quote["topUp"])


BUILDERS = {
    "create-offer": build_create_offer,
    "borrow": build_borrow,
    "repay": build_repay,
    "cancel-offer": build_cancel_offer,
    "claim-default": build_claim_default,
    "reserve-roll": build_reserve_roll,
    "execute-roll": build_execute_roll,
}


def cmd_build(ctx):
    a = ctx.args
    if a.offline:
        if a.action not in OFFLINE_ACTIONS:
            raise UsageError(f"--offline works only for {', '.join(OFFLINE_ACTIONS[:3])} and borrow with --collateral")
        if a.action == "borrow" and not a.collateral:
            raise UsageError("build-tx borrow --offline needs --collateral 0x...")
        if a.sender:
            ctx.note("--from checks need the chain; skipped with --offline")
            a.sender = None
    else:
        ctx.chain.pin()
    b = Builder(ctx)
    BUILDERS[a.action](b)
    ch = ctx.chain
    doc = {"command": "build-tx", "action": a.action, "chainId": CHAIN_ID, "block": None if a.offline else ch.info(),
           "offline": bool(a.offline), "unsigned": True, "sent": False, "signer": a.signer,
           "gasPrice": str(b.gas), "priorityGasPrice": "0", "from": a.sender, "facts": b.facts, "quote": b.quote,
           "checks": b.checks, "warnings": ctx.warnings, "transactions": b.txs}
    where = "offline: no block read" if a.offline else block_line(ch)
    lines = [f"build-tx {a.action} | {where}",
             f"gas: --gas-price {b.gas} wei (max fee per gas = max(1.5 gwei, 2 x base fee + 1)"
             + (", floor used offline" if a.offline else "") + "), --priority-gas-price 0"]
    q = b.quote
    if q and q["source"] == "RetainLens.quoteBorrow":
        lines.append(f"quote: valid {'yes' if q['valid'] else 'no'} | principal {hype(int(q['principal']))} HYPE | "
                     f"K {hype(int(q['repayAmount']))} HYPE | maturity if sealed now {utc_minutes(q['maturityIfNow'])}")
    elif q:
        lines.append(f"quote: reservable {'yes' if q['reservable'] else 'no'} | executable "
                     f"{'yes' if q['executable'] else 'no'} | reserved {hype(int(q['reservedHype']))} HYPE | fee "
                     f"{hype(int(q['commitmentFee']))} HYPE | top-up {hype(int(q['topUp']))} HYPE | new K "
                     f"{hype(int(q['newRepayAmount']))} HYPE")
    for c in b.checks:
        if c["ok"] is not False:  # failed checks are listed with the warnings
            lines.append(f"check [{'ok' if c['ok'] else '--'}] {c['check']}: {c['detail']}")
    lines += [f"WARNING: {w}" for w in ctx.warnings]
    for t in b.txs:
        lines += ["", f"step {t['step']} of {len(b.txs)}: {t['what']}",
                  f"  to         {t['to']}",
                  f"  value      {t['value']} wei"
                  + (f" ({hype(int(t['value']), 18)} HYPE)" if t["value"] != "0" else ""),
                  f"  function   {t['signature']}",
                  f"  args       " + ", ".join(f"{x['name']}={x['value']}" for x in t["args"]),
                  f"  data       {t['data']}",
                  f"  cast       {t['cast']}"]
    lines += ["", "These transactions are unsigned and nothing was sent. Check each step, then sign it yourself."]
    return 0, doc, lines


# ---------------------------------------------------------------- parser and main

COMMON_DEFAULTS = {
    "rpc_url": DEFAULT_RPC, "data_url": DEFAULT_DATA, "site_url": DEFAULT_SITE, "escrow": DEFAULT_ESCROW,
    "lens": DEFAULT_LENS, "cell_impl": DEFAULT_CELL_IMPL, "retain_token": DEFAULT_RETAIN,
    "rpc_only": False, "json": False,
}


def build_parser():
    S = argparse.SUPPRESS
    common = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    g = common.add_argument_group("network and output (allowed on every command)")
    g.add_argument("--rpc-url", type=arg_url, default=S, metavar="URL",
                   help=f"JSON-RPC endpoint (default {DEFAULT_RPC})")
    g.add_argument("--data-url", type=arg_url, default=S, metavar="URL",
                   help=f"public data feed with live.json and site_data.json (default {DEFAULT_DATA})")
    g.add_argument("--site-url", type=arg_url, default=S, metavar="URL",
                   help=f"site for links (default {DEFAULT_SITE})")
    g.add_argument("--escrow", type=arg_address, default=S, metavar="ADDR",
                   help=f"RetainEscrow (default {DEFAULT_ESCROW})")
    g.add_argument("--lens", type=arg_address, default=S, metavar="ADDR", help=f"RetainLens (default {DEFAULT_LENS})")
    g.add_argument("--cell-impl", type=arg_address, default=S, metavar="ADDR",
                   help=f"RetainCell implementation (default {DEFAULT_CELL_IMPL})")
    g.add_argument("--retain-token", type=arg_address, default=S, metavar="ADDR",
                   help=f"$RETAIN token (default {DEFAULT_RETAIN})")
    g.add_argument("--rpc-only", action="store_true", default=S, help="never touch the data URL")
    g.add_argument("--json", action="store_true", default=S, help="print one JSON document instead of tables")

    def leaf(sub, name, text, parents=()):
        return sub.add_parser(name, parents=[common, *parents], allow_abbrev=False, help=text, description=text)

    p = argparse.ArgumentParser(
        prog="retain_cli.py", parents=[common], allow_abbrev=False,
        description="Read retain on Elysium (chain 99901), verify loan cells, quote lender terms and build\n"
                    "unsigned transactions. Read-only: no keys, no signing, no broadcasting.",
        epilog="Common commands:\n"
               "  retain_cli.py status\n"
               "  retain_cli.py offers --all\n"
               "  retain_cli.py loans --active\n"
               "  retain_cli.py verify 3\n"
               "  retain_cli.py quote-lender --token MONTRA --ltv 0.45 --days 7 --rate-bps 400 --size-hype 1\n"
               "  retain_cli.py build-tx borrow --offer-id 2 --count-wei 1000000000000000000000 "
               "--min-principal-wei 10000000000000000\n"
               "Add --json to any command for machine output.",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"retain_cli.py {VERSION}")
    sub = p.add_subparsers(dest="command", required=True, metavar="command")

    leaf(sub, "status", "protocol state at one block, plus the public feed's summary")

    s = leaf(sub, "offers", "lender offers (open ones unless --all)")
    s.add_argument("--token", metavar="SYM|ADDR", help="only offers on this collateral (symbol or address)")
    s.add_argument("--all", action="store_true", help="every offer, not only open ones")
    s.add_argument("--wide", action="store_true", help="full addresses in the table")

    s = leaf(sub, "loans", "sealed loans and their cells")
    s.add_argument("--active", action="store_true", help="only ACTIVE loans")
    s.add_argument("--id", type=arg_id, metavar="N", help="one loan, in full")
    s.add_argument("--wide", action="store_true", help="full addresses in the table")

    s = leaf(sub, "verify", "check a loan's 45-byte cell and its sealed balance")
    s.add_argument("loan_id", type=arg_id, help="loan id (from 1)")

    s = leaf(sub, "quote-lender", "price an offer from the token's recorded HYPE price path")
    s.add_argument("--token", required=True, metavar="SYM|ADDR", help="collateral symbol or address")
    s.add_argument("--ltv", required=True, type=arg_decimal("0.05", "0.95", "ltv"),
                   help="HYPE lent per HYPE of collateral value today, 0.05 to 0.95")
    s.add_argument("--days", required=True, type=int, choices=TERM_DAYS, help="term: 3, 7 or 14 days")
    s.add_argument("--rate-bps", required=True, type=arg_rate, help="rate for the whole term in bps, 0 to 5000")
    s.add_argument("--size-hype", required=True, type=arg_decimal("0.01", None, "size-hype"),
                   help="HYPE to offer, at least 0.01")

    b = sub.add_parser("build-tx", parents=[common], allow_abbrev=False,
                       help="print unsigned transactions and cast send lines",
                       description="Print unsigned transactions (to, value, calldata) and a cast send line for "
                                   "each. Nothing is signed or sent.")
    tx = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    t = tx.add_argument_group("signing (done by you, elsewhere)")
    t.add_argument("--from", dest="sender", type=arg_address, metavar="ADDR",
                   help="your address: run read-only checks and simulations for it")
    t.add_argument("--signer", choices=("ledger", "trezor", "interactive"), default="ledger",
                   help="wallet flag for the cast line (default ledger)")
    t.add_argument("--offline", action="store_true",
                   help="no RPC at all (create-offer, cancel-offer, claim-default, borrow with --collateral)")
    acts = b.add_subparsers(dest="action", required=True, metavar="action")
    u256 = arg_uint(256)

    s = leaf(acts, "create-offer", "lend HYPE: post an offer", [tx])
    s.add_argument("--collateral", required=True, type=arg_address, metavar="ADDR")
    s.add_argument("--hype-per-token-wei", required=True, type=u256, metavar="INT",
                   help="HYPE wei per 1e18 base units of collateral")
    s.add_argument("--term-days", required=True, type=arg_uint(8), metavar="INT", help="3, 7 or 14")
    s.add_argument("--rate-bps", required=True, type=arg_uint(16), metavar="INT", help="rate for the term, max 5000")
    s.add_argument("--min-borrow-wei", required=True, type=u256, metavar="INT", help="smallest borrow, at least 1e16")
    s.add_argument("--amount-wei", required=True, type=u256, metavar="INT", help="HYPE sent with the offer")

    s = leaf(acts, "borrow", "approve the collateral, then borrow from an offer", [tx])
    s.add_argument("--offer-id", required=True, type=u256, metavar="INT")
    s.add_argument("--count-wei", required=True, type=u256, metavar="INT", help="collateral base units to seal")
    s.add_argument("--min-principal-wei", required=True, type=u256, metavar="INT",
                   help="revert unless at least this much HYPE is lent")
    s.add_argument("--collateral", type=arg_address, metavar="ADDR", help="required with --offline")

    s = leaf(acts, "repay", "repay a loan before maturity (value read on chain)", [tx])
    s.add_argument("--loan-id", required=True, type=u256, metavar="INT")

    s = leaf(acts, "cancel-offer", "take back an offer's available HYPE", [tx])
    s.add_argument("--offer-id", required=True, type=u256, metavar="INT")

    s = leaf(acts, "claim-default", "claim the sealed count of a matured, unpaid loan", [tx])
    s.add_argument("--loan-id", required=True, type=u256, metavar="INT")

    s = leaf(acts, "reserve-roll", "approve the $RETAIN deposit, then reserve a line for a loan", [tx])
    s.add_argument("--loan-id", required=True, type=u256, metavar="INT")
    s.add_argument("--line-id", required=True, type=u256, metavar="INT")

    s = leaf(acts, "execute-roll", "roll a loan onto its reserved line", [tx])
    s.add_argument("--loan-id", required=True, type=u256, metavar="INT")
    return p


COMMANDS = {
    "status": cmd_status,
    "offers": cmd_offers,
    "loans": cmd_loans,
    "verify": cmd_verify,
    "quote-lender": cmd_quote_lender,
    "build-tx": cmd_build,
}


def parse(argv):
    args = build_parser().parse_args(argv)
    for key, value in COMMON_DEFAULTS.items():
        if not hasattr(args, key):
            setattr(args, key, value)
    return args


def main(argv=None, transport=None, fetch=None, out=None, err=None):
    """Run one command. transport and fetch replace the network (used by the tests)."""
    out = out or sys.stdout
    err = err or sys.stderr
    try:
        args = parse(argv)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else (0 if stop.code is None else 2)
    ctx = Ctx(args, transport, fetch, out, err)
    try:
        code, doc, lines = COMMANDS[args.command](ctx)
    except UsageError as e:
        err.write(f"usage error: {e}\n")
        return 2
    except CliError as e:
        err.write(f"error: {e}\n")
        for w in ctx.warnings:
            err.write(f"WARNING: {w}\n")
        if args.json:
            out.write(jdump({"ok": False, "command": args.command, "chainId": CHAIN_ID, "block": ctx.chain.info(),
                             "error": str(e), "warnings": ctx.warnings}) + "\n")
        return 1
    except KeyboardInterrupt:
        err.write("interrupted\n")
        return 130
    if args.json:
        out.write(jdump(doc) + "\n")
    else:
        out.write("\n".join(lines) + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
