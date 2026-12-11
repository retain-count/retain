#!/usr/bin/env python3
"""Tests for retain_cli.py. Standard library unittest only.

Offline tests feed canned JSON-RPC replies built here word by word; nothing touches the network.
Set RETAIN_LIVE=1 to also run the read-only checks against Elysium mainnet and the public data URL.
Run from the repository root: python3 -m unittest -v contracts/script/test_retain_cli.py
"""
import base64
import contextlib
import datetime
import io
import json
import os
import pathlib
import re
import struct
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
CONTRACTS = HERE.parent
sys.path.insert(0, str(HERE))

import retain_cli as cli  # noqa: E402

ESCROW = "0x1c3ad48dedf52fd1ea547535ebaada89eebec81d"
LENS = "0xd3b8b21e3d1b843309eadf905c6cc178a5edc712"
IMPL = "0xda2034cb9ddcf713da41a36a86a588987b9b5f55"
RETAIN = "0x95b1a956c528cad84ae1781896f9a798c38e2dc8"
SETTER = "0x" + "5e" * 20
TOKEN_A = "0x" + "a1" * 20
TOKEN_B = "0x" + "b2" * 20
TOKEN_Q = "0x" + "d4" * 20
LENDER = "0x" + "11" * 20
LENDER2 = "0x" + "12" * 20
LINE_LENDER = "0x" + "13" * 20
BORROWER = "0x" + "22" * 20
CELL1, CELL2, CELL3 = "0x" + "c1" * 20, "0x" + "c2" * 20, "0x" + "c3" * 20
OTHER = "0x" + "ee" * 20
ZERO = "0x" + "00" * 20
BLOCK = 0x153518A
TS = 1796971200
BASE_FEE = 10**8
E18 = 10**18

# selectors as published in the compiled artifacts (hex, no prefix)
S_PROTOCOL, S_GET_OFFERS, S_GET_LOANS, S_GET_LINES = "0b88f3a2", "97d6eb19", "86b20104", "80f66064"
S_QUOTE_BORROW, S_QUOTE_ROLL = "2f3c33ba", "dd6bd090"
S_OFFERS, S_LOANS, S_RESERVATIONS, S_CELL_IMPL, S_RETAIN_TOKEN = "8a72ea6a", "e1ec3c68", "067cf832", "9e89a9f0", "dc6d0271"
S_CREATE, S_CANCEL, S_BORROW, S_REPAY, S_CLAIM = "25bdee13", "ef706adf", "adf459ca", "371fd8e6", "facd66c7"
S_RESERVE, S_EXECUTE = "bdd9a561", "27e4143b"
S_APPROVE, S_ALLOWANCE, S_BALANCE, S_DECIMALS, S_SYMBOL = "095ea7b3", "dd62ed3e", "70a08231", "313ce567", "95d89b41"
# error selectors, recorded from `cast sig`
E_INSUFFICIENT_LIQUIDITY, E_ALREADY_RESERVED, E_ERC20_ALLOWANCE = "bb55fd27", "87b34a06", "fb8f41b2"
E_ERROR_STRING, E_PANIC = "08c379a0", "4e487b71"

RUNTIME_HEAD, RUNTIME_TAIL = "363d3d373d3d3d363d73", "5af43d82803e903d91602b57fd5bf3"


def w(value):
    return format(value, "064x")


def wa(address):
    return "0" * 24 + address[2:].lower()


def ret(*parts):
    return "0x" + "".join(parts)


def data(sel, *parts):
    return "0x" + sel + "".join(parts)


def text_ret(text):
    raw = text.encode()
    padded = raw.hex().ljust(64 * ((len(raw) + 31) // 32), "0")
    return ret(w(32), w(len(raw)), padded)


def runtime(impl):
    return "0x" + RUNTIME_HEAD + impl[2:] + RUNTIME_TAIL


def utc(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def revert(sel, *parts):
    return {"code": 3, "message": "execution reverted", "data": data(sel, *parts)}


class FakeChain:
    """A JSON-RPC transport that answers from fixtures and records every request."""

    def __init__(self, base_fee=BASE_FEE, chain_id=99901):
        self.base_fee = base_fee
        self.chain_id = chain_id
        self.calls = {}
        self.sims = {}
        self.code = {}
        self.log = []
        self.tags = []
        self.missing = []
        self.posts = 0

    def on(self, to, calldata, result):
        self.calls[(to, calldata)] = result

    def sim(self, sender, to, calldata, value, result):
        self.sims[(sender, to, calldata, value)] = result

    def __call__(self, payload):
        self.posts += 1
        items = payload if isinstance(payload, list) else [payload]
        replies = [self.answer(item) for item in items]
        return replies if isinstance(payload, list) else replies[0]

    def answer(self, item):
        method, params = item["method"], item["params"]
        self.log.append((method, params))

        def ok(result):
            return {"jsonrpc": "2.0", "id": item["id"], "result": result}

        def bad(error):
            return {"jsonrpc": "2.0", "id": item["id"], "error": error}

        if method == "eth_chainId":
            return ok(hex(self.chain_id))
        if method == "eth_blockNumber":
            return ok(hex(BLOCK))
        if method == "eth_getBlockByNumber":
            self.tags.append(params[0])
            return ok({"number": hex(BLOCK), "timestamp": hex(TS), "baseFeePerGas": hex(self.base_fee),
                       "hash": "0x" + "ab" * 32})
        if method == "eth_getCode":
            self.tags.append(params[1])
            return ok(self.code.get(params[0], "0x"))
        if method == "eth_call":
            tx, tag = params
            self.tags.append(tag)
            if "from" in tx:
                result = self.sims.get((tx["from"], tx["to"], tx["data"], int(tx.get("value", "0x0"), 16)))
            else:
                result = self.calls.get((tx["to"], tx["data"]))
            if result is None:
                self.missing.append((method, params))
                return bad({"code": -32000, "message": "no fixture"})
            return bad(result) if isinstance(result, dict) else ok(result)
        return bad({"code": -32601, "message": "method not found"})


def offer_words(lender, term, rate, collateral, hpt, min_borrow, available):
    return [wa(lender), w(term), w(rate), wa(collateral), w(hpt), w(min_borrow), w(available)]


OFFERS = {
    1: offer_words(LENDER, 7, 400, TOKEN_A, 1457464514816390, 10**16, 1167641769),
    2: offer_words(LENDER, 7, 400, TOKEN_A, 1457464514816390, 10**16, 0),
    3: offer_words(LENDER2, 3, 250, TOKEN_B, 10**14, 10**16, 5 * 10**17),
}
MATURITY2 = TS + 4 * 86400 + 21 * 3600 + 3 * 60 + 20
LOANS = {
    1: [wa(BORROWER), w(2), w(TS - 1000), wa(LENDER), wa(TOKEN_A), wa(CELL1), w(31005680452681028479),
        w(47449162968394722)],
    2: [wa(BORROWER), w(1), w(MATURITY2), wa(LENDER), wa(TOKEN_A), wa(CELL2), w(655117370000000000000),
        w(993002732607433027)],
    3: [wa(BORROWER), w(1), w(TS - 10), wa(LENDER), wa(TOKEN_B), wa(CELL3), w(6688171704000000000000),
        w(1039999999874317571)],
}
NO_RESERVATION = [w(0), w(0), w(0), w(0), w(0), wa(ZERO), w(0)]
RESERVATION2 = [w(1), w(954810320982481218), w(9548103209824812180000), w(0), w(0), wa(ZERO), w(0)]
LOAN_TAIL = {1: NO_RESERVATION + [w(0), w(1)], 2: RESERVATION2 + [w(2), w(0)], 3: NO_RESERVATION + [w(1), w(1)]}
LINE1 = [w(1), wa(LINE_LENDER), w(1), w(TS + 3 * 86400), wa(TOKEN_A), w(500), w(604800), w(100),
         w(1457464514816390), w(954810320982481218), w(0), w(5 * 10**22)]
BORROW_COUNT = 2 * 10**21
ROLL_QUOTE = dict(expiryOk=1, reservable=1, executable=0, reservedHype=954810320982481218,
                  commitmentFee=9548103209824813, retainDeposit=9548103209824812180000,
                  refiUsed=954810320982481218, topUp=38192411625, newRepayAmount=1002550837031605279,
                  newMaturityIfNow=TS + 604800)


def roll_ret(**override):
    q = dict(ROLL_QUOTE, **override)
    keys = ("expiryOk", "reservable", "executable", "reservedHype", "commitmentFee", "retainDeposit", "refiUsed",
            "topUp", "newRepayAmount", "newMaturityIfNow")
    return ret(*[w(q[k]) for k in keys])


def standard_chain(base_fee=BASE_FEE, reservation2=RESERVATION2):
    c = FakeChain(base_fee=base_fee)
    c.on(LENS, data(S_PROTOCOL), ret(wa(ESCROW), wa(IMPL), wa(RETAIN), wa(SETTER), w(10**22), w(5 * 10**22), w(3),
                                     w(3), w(1), w(10**16), w(10**16), w(5000), w(2000), w(TS)))
    c.on(RETAIN, data(S_DECIMALS), ret(w(18)))
    c.on(RETAIN, data(S_SYMBOL), text_ret("RETAIN"))
    for token, sym, dec in ((TOKEN_A, "KNTQ", 18), (TOKEN_B, "MONTRA", 18), (TOKEN_Q, "QTK", 18)):
        c.on(token, data(S_SYMBOL), text_ret(sym))
        c.on(token, data(S_DECIMALS), ret(w(dec)))
        c.code[token] = "0x6080604052"
    c.on(LENS, data(S_GET_OFFERS, w(1), w(3)),
         ret(w(32), w(3), *[w(i) + "".join(OFFERS[i]) for i in (1, 2, 3)]))
    c.on(LENS, data(S_GET_LOANS, w(1), w(3)),
         ret(w(32), w(3), *[w(i) + "".join(LOANS[i]) + "".join(LOAN_TAIL[i]) for i in (1, 2, 3)]))
    for i in (1, 2, 3):
        c.on(LENS, data(S_GET_LOANS, w(i), w(1)), ret(w(32), w(1), w(i) + "".join(LOANS[i]) + "".join(LOAN_TAIL[i])))
        c.on(ESCROW, data(S_OFFERS, w(i)), ret(*OFFERS[i]))
        c.on(ESCROW, data(S_LOANS, w(i)), ret(*LOANS[i]))
    c.on(ESCROW, data(S_LOANS, w(9)), ret(*[w(0)] * 8))
    c.on(ESCROW, data(S_OFFERS, w(9)), ret(*[w(0)] * 7))
    c.on(ESCROW, data(S_RESERVATIONS, w(2)), ret(*reservation2))
    c.on(ESCROW, data(S_RESERVATIONS, w(3)), ret(*NO_RESERVATION))
    c.on(ESCROW, data(S_CELL_IMPL), ret(wa(IMPL)))
    c.on(ESCROW, data(S_RETAIN_TOKEN), ret(wa(RETAIN)))
    c.code[CELL2] = runtime(IMPL)
    c.code[CELL1] = runtime(IMPL)
    c.on(TOKEN_A, data(S_BALANCE, wa(CELL2)), ret(w(655117370000000000000)))
    c.on(TOKEN_A, data(S_BALANCE, wa(CELL1)), ret(w(0)))
    c.on(LENS, data(S_GET_LINES, w(1), w(1)), ret(w(32), w(1), "".join(LINE1)))
    c.on(LENS, data(S_GET_LINES, w(7), w(1)), ret(w(32), w(0)))
    c.on(LENS, data(S_QUOTE_BORROW, w(3), w(BORROW_COUNT)),
         ret(w(1), w(2 * 10**17), w(205 * 10**15), w(TS + 3 * 86400)))
    c.on(LENS, data(S_QUOTE_ROLL, w(2), w(1)), roll_ret())
    return c


LIVE = {
    "deployed": True, "chainId": 99901, "block": BLOCK - 50, "timestamp": TS - 90, "escrow": ESCROW,
    "offers": [{"id": 1, "source": "internal-marker"}],
    "filledOffers": [{"id": 1, "loansSealed": 2, "status": "FILLED", "source": "internal-marker"}],
    "offerSummary": {"totalCount": 3, "openCount": 1, "filledCount": 1, "sealedLoans": 3, "activeLoans": 2,
                     "repaidLoans": 1, "defaultedLoans": 0},
}


def pack_path(deltas):
    return base64.b64encode(b"".join(struct.pack("<3h", d, 0, 0) for d in deltas)).decode()


def synthetic_h1():
    """800 hourly closes: a halving at index 50 (outside the last 30 days) and another at index 179."""
    deltas = [0] * 800
    deltas[50] = -4096
    deltas[179] = -4096
    return {"t0": TS - 799 * 3600, "dt": 3600, "l0": -40000, "d": pack_path(deltas)}


def site_data():
    return {
        "asof": {"block": BLOCK - 900, "t": TS - 600},
        "tokens": [
            {"a": TOKEN_Q, "s": "QTK", "n": "Q token", "pxH": 0.0002, "dec": 18, "dd7": -0.6, "liq": 100.0,
             "vol": 3.0, "h1": synthetic_h1()},
            {"a": OTHER, "s": "qtk", "pxH": 1.0, "dec": 18, "dd7": -0.1, "liq": 5.0, "h1": None},
        ],
    }


def fetcher(docs, log=None):
    def fetch(url):
        if log is not None:
            log.append(url)
        name = url.rsplit("/", 1)[-1]
        if name not in docs:
            raise cli.DataError(f"HTTP 404 for {name}")
        return json.loads(json.dumps(docs[name]))

    return fetch


def no_network(*_args, **_kwargs):
    raise AssertionError("network used in an offline test")


def run(argv, chain=None, docs=None, fetch=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(io.StringIO()):
        code = cli.main(argv, transport=chain if chain is not None else no_network,
                        fetch=fetch or (fetcher(docs) if docs is not None else no_network), out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def load_abi(*names):
    for name in names:
        for path in (CONTRACTS / "out" / f"{name}.sol" / f"{name}.json", CONTRACTS / "abi" / f"{name}.json",
                     CONTRACTS / "abi" / f"{name}.abi.json"):
            if path.is_file():
                doc = json.loads(path.read_text())
                return doc["abi"] if isinstance(doc, dict) else doc
    return None


def canonical(entry):
    def kind(p):
        if p["type"].startswith("tuple"):
            return "(" + ",".join(kind(c) for c in p["components"]) + ")" + p["type"][5:]
        return p["type"]

    return entry["name"] + "(" + ",".join(kind(p) for p in entry.get("inputs", [])) + ")"


# ---------------------------------------------------------------- keccak and selectors

class KeccakTest(unittest.TestCase):
    def test_known_vectors(self):
        self.assertEqual(cli.keccak256(b"").hex(), "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470")
        self.assertEqual(cli.keccak256(b"abc").hex(), "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45")
        self.assertEqual(cli.selector("transfer(address,uint256)"), "a9059cbb")
        self.assertEqual(cli.selector("Error(string)"), E_ERROR_STRING)
        self.assertEqual(cli.selector("Panic(uint256)"), E_PANIC)

    def test_block_boundaries(self):
        # 135 bytes needs the single 0x81 pad byte; 136 and 272 add a full padding block.
        seen = {cli.keccak256(b"a" * n).hex() for n in (134, 135, 136, 137, 271, 272)}
        self.assertEqual(len(seen), 6)
        self.assertEqual(cli.keccak256(b"a" * 135).hex(),
                         "34367dc248bbd832f4e3e69dfaac2f92638bd0bbd18f2912ba4ef454919cf446")

    def test_selectors_listed_in_brief(self):
        want = {"borrow": S_BORROW, "createOffer": S_CREATE, "cancelOffer": S_CANCEL, "claimDefault": S_CLAIM,
                "repay": S_REPAY, "reserveRoll": S_RESERVE, "executeReservedRoll": S_EXECUTE, "loans": S_LOANS,
                "offers": S_OFFERS, "reservations": S_RESERVATIONS, "cellImpl": S_CELL_IMPL,
                "protocolState": S_PROTOCOL, "getOffers": S_GET_OFFERS, "getLoans": S_GET_LOANS,
                "getRefiLines": S_GET_LINES, "quoteBorrow": S_QUOTE_BORROW, "quoteRoll": S_QUOTE_ROLL,
                "approve": S_APPROVE, "balanceOf": S_BALANCE, "decimals": S_DECIMALS, "symbol": S_SYMBOL,
                "allowance": S_ALLOWANCE, "retainToken": S_RETAIN_TOKEN}
        for name, sel in want.items():
            self.assertEqual(cli.SEL[name], sel, name)
        self.assertEqual(cli.ERRORS[E_INSUFFICIENT_LIQUIDITY], "InsufficientLiquidity()")
        self.assertEqual(cli.ERRORS[E_ALREADY_RESERVED], "AlreadyReserved()")
        self.assertEqual(cli.ERRORS[E_ERC20_ALLOWANCE], "ERC20InsufficientAllowance(address,uint256,uint256)")

    def test_artifact_method_identifiers(self):
        paths = [CONTRACTS / "out" / f"{n}.sol" / f"{n}.json" for n in ("RetainEscrow", "RetainLens", "ERC20")]
        if not all(p.is_file() for p in paths):
            self.skipTest("compiled artifacts (contracts/out) are not present; run forge build to check every selector")
        count = 0
        for path in paths:
            for sig, sel in json.loads(path.read_text())["methodIdentifiers"].items():
                self.assertEqual(cli.selector(sig), sel, sig)
                count += 1
        self.assertGreater(count, 40)

    def test_signatures_exist_in_abi(self):
        found_any = False
        for contract, names in cli.CONTRACT_FUNCTIONS.items():
            abi = load_abi(contract) if contract != "ERC20" else load_abi("ERC20", "IERC20Metadata")
            if abi is None:
                continue
            found_any = True
            sigs = {canonical(e) for e in abi if e.get("type") == "function"}
            for name in names:
                self.assertIn(cli.SIG[name], sigs, f"{contract}: {cli.SIG[name]}")
        if not found_any:
            self.skipTest("no ABI files under contracts/out or contracts/abi")

    def test_error_signatures_exist_in_abi(self):
        escrow = load_abi("RetainEscrow")
        if escrow is None:
            self.skipTest("RetainEscrow ABI not present")
        errors = {canonical(e) for e in escrow if e.get("type") == "error"}
        self.assertEqual(set(cli.ESCROW_ERRORS), errors)
        erc20 = load_abi("ERC20")
        if erc20 is not None:
            self.assertEqual(set(cli.ERC20_ERRORS), {canonical(e) for e in erc20 if e.get("type") == "error"})


# ---------------------------------------------------------------- decoders

class DecoderTest(unittest.TestCase):
    def test_protocol_state(self):
        raw = ret(wa(ESCROW), wa(IMPL), wa(RETAIN), wa(SETTER), w(10**22), w(5 * 10**22), w(7), w(6), w(1),
                  w(10**16), w(10**16), w(5000), w(2000), w(TS))
        s = cli.decode_protocol_state(raw)
        self.assertEqual((s["escrow"], s["cellImpl"], s["retainToken"], s["tokenSetter"]), (ESCROW, IMPL, RETAIN, SETTER))
        self.assertEqual((s["offerCount"], s["loanCount"], s["refiLineCount"]), (7, 6, 1))
        self.assertEqual((s["retainPerHype"], s["maxRateBps"], s["maxCommitmentFeeBps"], s["timestamp"]),
                         (10**22, 5000, 2000, TS))

    def test_offer_rows(self):
        rows = cli.decode_offer_rows(ret(w(32), w(2), w(1) + "".join(OFFERS[1]), w(3) + "".join(OFFERS[3])))
        self.assertEqual([r["id"] for r in rows], [1, 3])
        self.assertEqual(rows[0], {"id": 1, "lender": LENDER, "termDays": 7, "rateBps": 400, "collateral": TOKEN_A,
                                   "hypePerToken": 1457464514816390, "minBorrowHype": 10**16, "available": 1167641769})
        self.assertEqual(rows[1]["termDays"], 3)

    def test_loan_rows(self):
        rows = cli.decode_loan_rows(ret(w(32), w(1), w(2) + "".join(LOANS[2]) + "".join(LOAN_TAIL[2])))
        r = rows[0]
        self.assertEqual((r["id"], r["rc"], r["matured"]), (2, 2, False))
        self.assertEqual(r["loan"]["cell"], CELL2)
        self.assertEqual(r["loan"]["count"], 655117370000000000000)
        self.assertEqual(r["loan"]["maturity"], MATURITY2)
        self.assertEqual(r["reservation"]["lineId"], 1)
        self.assertEqual(r["reservation"]["retainDeposit"], 9548103209824812180000)

    def test_loans_getter_and_quotes(self):
        loan = cli.decode_loan(cli.words(ret(*LOANS[3]), 8))
        self.assertEqual((loan["status"], loan["collateral"], loan["repayAmount"]), (1, TOKEN_B, 1039999999874317571))
        q = cli.decode_quote_roll(roll_ret())
        self.assertEqual((q["expiryOk"], q["reservable"], q["executable"]), (True, True, False))
        self.assertEqual((q["commitmentFee"], q["topUp"]), (9548103209824813, 38192411625))
        b = cli.decode_quote_borrow(ret(w(0), w(5), w(6), w(7)))
        self.assertEqual(b, {"valid": False, "principal": 5, "repayAmount": 6, "maturityIfNow": 7})
        lines = cli.decode_line_rows(ret(w(32), w(1), "".join(LINE1)))
        self.assertEqual((lines[0]["id"], lines[0]["lender"], lines[0]["refiDuration"]), (1, LINE_LENDER, 604800))

    def test_rejects_malformed(self):
        with self.assertRaises(cli.CliError):
            cli.decode_offer_rows(ret(w(64), w(0)))
        with self.assertRaises(cli.CliError):
            cli.decode_offer_rows(ret(w(32), w(2), w(1) + "".join(OFFERS[1])))
        with self.assertRaises(cli.CliError):
            cli.decode_loan(cli.words(ret(w(1 << 160), *LOANS[2][1:]), 8))
        with self.assertRaises(cli.CliError):
            cli.decode_loan(cli.words(ret(LOANS[2][0], w(4), *LOANS[2][2:]), 8))
        with self.assertRaises(cli.CliError):
            cli.words("0x1234")

    def test_revert_names(self):
        self.assertEqual(cli.decode_revert(data(E_INSUFFICIENT_LIQUIDITY)), "InsufficientLiquidity()")
        self.assertEqual(cli.decode_revert(data(E_ERC20_ALLOWANCE, wa(ESCROW), w(5), w(9))),
                         f"ERC20InsufficientAllowance({ESCROW}, 5, 9)")
        self.assertEqual(cli.decode_revert(data(E_ERROR_STRING, w(32), w(4), "6e6f706521".ljust(64, "0")[:64])),
                         "Error('nope')")
        self.assertEqual(cli.decode_revert(data(E_PANIC, w(0x11))), "Panic(0x11)")
        self.assertIn("unknown error 0xdeadbeef", cli.decode_revert("0xdeadbeef"))
        self.assertEqual(cli.decode_revert("0x"), "reverted without a reason")

    def test_symbol_forms(self):
        self.assertEqual(cli.decode_text(text_ret("MONTRA")), "MONTRA")
        self.assertEqual(cli.decode_text("0x" + b"OLD".hex().ljust(64, "0")), "OLD")
        self.assertEqual(cli.clean_text("A‮B\x07C"), "ABC")


# ---------------------------------------------------------------- safety

class SafetyTest(unittest.TestCase):
    def all_option_strings(self):
        found, stack = [], [cli.build_parser()]
        while stack:
            parser = stack.pop()
            for action in parser._actions:
                found += action.option_strings
                if hasattr(action, "choices") and isinstance(action.choices, dict):
                    stack += [p for p in action.choices.values() if hasattr(p, "_actions")]
        return found

    def test_no_secret_options(self):
        options = self.all_option_strings()
        self.assertIn("--from", options)
        for option in options:
            for word in ("key", "mnemonic", "seed", "password", "secret", "keystore"):
                self.assertNotIn(word, option.lower(), option)

    def test_parser_rejects_secret_flags(self):
        flag = "--private" + "-key"
        for argv in (["status", flag, "abc"], ["build-tx", "repay", "--loan-id", "1", "--mnemonic", "x y z"],
                     [flag, "abc", "status"], ["build-tx", "cancel-offer", "--offer-id", "1", "--offline", "--priv", "k"]):
            code, out, _ = run(argv)
            self.assertEqual(code, 2, argv)
            self.assertEqual(out, "")

    def test_source_has_no_send_paths(self):
        source = (HERE / "retain_cli.py").read_text()
        for banned in ("eth_" + "sendTransaction", "eth_" + "sendRawTransaction", "--private" + "-key",
                       "os." + "environ", "get" + "env", "get" + "pass", "input" + "("):
            self.assertNotIn(banned, source)

    def test_rpc_allowlist(self):
        chain = FakeChain()
        rpc = cli.Rpc("http://127.0.0.1:9", chain)
        for method in ("eth_" + "sendRawTransaction", "eth_" + "sendTransaction", "eth_sign", "personal_sign",
                       "eth_getLogs"):
            with self.assertRaises(cli.CliError):
                rpc.batch([("eth_chainId", []), (method, ["0x00"])])
        self.assertEqual(chain.posts, 0)
        self.assertEqual(rpc.batch([("eth_chainId", [])]), ["0x1863d"])

    def test_wrong_chain(self):
        code, _, err = run(["status"], FakeChain(chain_id=1), {})
        self.assertEqual(code, 1)
        self.assertIn("expected Elysium 99901", err)

    def test_rate_limited_items_are_retried_alone(self):
        waits, sent = [], []
        state = {"first": True}

        def transport(payload):
            items = payload if isinstance(payload, list) else [payload]
            sent.append([i["id"] for i in items])
            out = []
            for item in items:
                if item["id"] == 2 and state["first"]:
                    state["first"] = False
                    out.append({"jsonrpc": "2.0", "id": 2, "error": {"code": -32017, "message": "Rate Limit Exceeded."}})
                else:
                    out.append({"jsonrpc": "2.0", "id": item["id"], "result": hex(item["id"])})
            return out if isinstance(payload, list) else out[0]

        original = cli._pause
        cli._pause = waits.append
        try:
            results = cli.Rpc("http://127.0.0.1:9", transport).batch([("eth_chainId", []), ("eth_blockNumber", []),
                                                                       ("eth_chainId", [])])
        finally:
            cli._pause = original
        self.assertEqual(results, ["0x1", "0x2", "0x3"])
        self.assertEqual(sent, [[1, 2, 3], [2]])
        self.assertEqual(len(waits), 1)
        self.assertTrue(1.0 <= waits[0] < 1.5)
        self.assertEqual([round(cli.backoff(i)) for i in range(4)], [1, 2, 4, 8])


# ---------------------------------------------------------------- status, offers, loans, verify

class ReadCommandsTest(unittest.TestCase):
    def assert_pinned(self, chain):
        self.assertTrue(chain.tags)
        self.assertEqual(set(chain.tags), {hex(BLOCK)})
        self.assertEqual(chain.log[0][0], "eth_chainId")
        self.assertEqual(sum(1 for m, _ in chain.log if m == "eth_blockNumber"), 1)

    def test_status_human(self):
        chain = standard_chain()
        code, out, err = run(["status"], chain, {"live.json": LIVE})
        self.assertEqual(code, 0)
        self.assert_pinned(chain)
        self.assertIn(f"block           {BLOCK}  {utc(TS)}", out)
        self.assertIn("offers          3", out)
        self.assertIn("10000 $RETAIN deposited per HYPE reserved", out)
        self.assertIn(f"live.json  block {BLOCK - 50} ({utc(TS - 90)}, 50 blocks / 1m 30s behind", out)
        self.assertIn("3 sealed, 2 active, 1 repaid, 0 defaulted", out)
        self.assertEqual(err, "")
        self.assertLessEqual(chain.posts, 4)

    def test_status_json_and_live_failure(self):
        chain = standard_chain()
        code, out, err = run(["status", "--json"], chain, {})
        self.assertEqual(code, 0)
        doc = json.loads(out)
        self.assertEqual(doc["chainId"], 99901)
        self.assertEqual(doc["block"]["number"], BLOCK)
        self.assertEqual(doc["block"]["utc"], utc(TS))
        self.assertEqual(doc["protocol"]["retainPerHype"], str(10**22))
        self.assertIsNone(doc["live"])
        self.assertIn("live.json unavailable", err)

    def test_status_rpc_only_skips_data(self):
        urls = []
        code, out, _ = run(["--json", "status", "--rpc-only"], standard_chain(), fetch=fetcher({"live.json": LIVE}, urls))
        self.assertEqual(code, 0)
        self.assertEqual(urls, [])
        self.assertIsNone(json.loads(out)["live"])

    def test_offers_all_states(self):
        chain = standard_chain()
        code, out, _ = run(["offers", "--all"], chain, {"live.json": LIVE})
        self.assertEqual(code, 0)
        self.assert_pinned(chain)
        rows = {int(line.split()[0]): line for line in out.splitlines() if re.match(r"\s*\d+\s", line)}
        self.assertIn("FILLED (2 loans)", rows[1])
        self.assertIn("CANCELLED", rows[2])
        self.assertIn("OPEN", rows[3])
        self.assertIn("0.0014574645", rows[1])
        self.assertIn("400 bps (4.00%)", rows[1])
        self.assertIn("250 bps (2.50%)", rows[3])
        self.assertIn("0.500000", rows[3])
        self.assertIn(str(BLOCK), out.splitlines()[0])
        self.assertNotIn("internal-marker", out)

    def test_offers_default_and_filters(self):
        code, out, _ = run(["offers", "--json"], standard_chain(), {"live.json": LIVE})
        doc = json.loads(out)
        self.assertEqual([o["id"] for o in doc["offers"]], [3])
        self.assertNotIn("source", json.dumps(doc))
        code, out, _ = run(["offers", "--all", "--token", "kntq", "--json"], standard_chain(), {"live.json": LIVE})
        doc = json.loads(out)
        self.assertEqual([(o["id"], o["state"]) for o in doc["offers"]], [(1, "FILLED"), (2, "CANCELLED")])
        self.assertEqual(doc["offers"][0]["loansSealed"], 2)
        self.assertEqual(doc["offers"][0]["hypePerToken"], "1457464514816390")
        code, out, _ = run(["offers", "--token", TOKEN_B, "--json"], standard_chain(), {"live.json": LIVE})
        self.assertEqual([o["id"] for o in json.loads(out)["offers"]], [3])
        code, _, err = run(["offers", "--token", "NOPE"], standard_chain(), {"live.json": LIVE})
        self.assertEqual(code, 1)
        self.assertIn("NOPE", err)

    def test_offers_without_live_json(self):
        code, out, _ = run(["offers", "--all", "--rpc-only", "--json"], standard_chain())
        doc = json.loads(out)
        self.assertEqual([o["state"] for o in doc["offers"]], ["CLOSED", "CLOSED", "OPEN"])

    def test_loans_table(self):
        chain = standard_chain()
        code, out, _ = run(["loans"], chain)
        self.assertEqual(code, 0)
        self.assert_pinned(chain)
        rows = {int(line.split()[0]): line for line in out.splitlines() if re.match(r"\s*\d+\s", line)}
        self.assertIn("REPAID", rows[1])
        self.assertIn("31.005680452681028479", rows[1])
        self.assertIn("ACTIVE", rows[2])
        self.assertIn("655.11737", rows[2])
        self.assertIn("0.993003", rows[2])
        self.assertIn("4d 21h 03m", rows[2])
        self.assertIn("https://retaincount.xyz/#loan/2", rows[2])
        self.assertIn("MATURED", rows[3])
        self.assertIn(datetime.datetime.fromtimestamp(MATURITY2, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
                      rows[2])

    def test_loans_filters_and_json(self):
        code, out, _ = run(["loans", "--active", "--json"], standard_chain())
        doc = json.loads(out)
        self.assertEqual([(v["id"], v["status"], v["rc"]) for v in doc["loans"]], [(2, "ACTIVE", 2), (3, "MATURED", 1)])
        self.assertEqual(doc["loans"][0]["cell"], CELL2)
        self.assertEqual(doc["loans"][0]["count"], "655117370000000000000")
        code, out, _ = run(["loans", "--id", "2"], standard_chain())
        self.assertEqual(code, 0)
        self.assertIn(f"cell         {CELL2}", out)
        self.assertIn("reserve line 1 locked", out)
        code, _, err = run(["loans", "--id", "9"], standard_chain())
        self.assertEqual(code, 1)
        self.assertIn("does not exist", err)

    def test_verify_pass(self):
        chain = standard_chain()
        code, out, _ = run(["verify", "2"], chain)
        self.assertEqual(code, 0, out)
        self.assert_pinned(chain)
        self.assertTrue(out.rstrip().endswith("PASS"))
        self.assertIn("45 bytes, EIP-1167 proxy", out)
        code, out, _ = run(["verify", "2", "--json"], standard_chain())
        doc = json.loads(out)
        self.assertTrue(doc["pass"])
        self.assertEqual(doc["loan"]["cellCodeBytes"], 45)
        self.assertEqual(doc["block"]["number"], BLOCK)

    def test_verify_ended_loan_with_empty_cell_passes(self):
        chain = standard_chain()
        code, out, _ = run(["verify", "1"], chain)
        self.assertEqual(code, 0, out)

    def test_verify_fail_paths(self):
        chain = standard_chain()
        chain.code[CELL2] = runtime(OTHER)
        code, out, _ = run(["verify", "2"], chain)
        self.assertEqual(code, 1)
        self.assertIn("FAIL: cell", out)
        chain = standard_chain()
        chain.code[CELL2] = runtime(IMPL) + "00"
        self.assertEqual(run(["verify", "2"], chain)[0], 1)
        chain = standard_chain()
        chain.on(TOKEN_A, data(S_BALANCE, wa(CELL2)), ret(w(655117370000000000000 - 1)))
        code, out, _ = run(["verify", "2", "--json"], chain)
        self.assertEqual(code, 1)
        doc = json.loads(out)
        self.assertFalse(doc["pass"])
        self.assertIn("short", doc["reason"])
        chain = standard_chain()
        chain.on(ESCROW, data(S_CELL_IMPL), ret(wa(OTHER)))
        code, out, _ = run(["verify", "2"], chain)
        self.assertEqual(code, 1)
        self.assertIn("is not the expected", out)
        code, out, _ = run(["verify", "9"], standard_chain())
        self.assertEqual(code, 1)
        self.assertIn("FAIL: loan 9 does not exist", out)


# ---------------------------------------------------------------- quote-lender

class QuoteLenderTest(unittest.TestCase):
    def test_round_numbers(self):
        D = cli.decimal.Decimal
        q = cli.lender_quote(0.0002, 18, D("0.5"), D("1"), 3, 400, -0.6, None)
        self.assertEqual(q["hypePerToken"], 10**14)
        self.assertEqual(q["amount"], E18)
        self.assertEqual(q["count"], 10**22)
        self.assertEqual(q["principal"], E18)
        self.assertEqual(q["repayAmount"], 104 * 10**16)
        self.assertEqual(q["rk"], D("0.52"))
        self.assertEqual(q["deeper"], "worst 7-day drop")
        rows = [(s["priceChange"], s["countValue"], s["lenderHolds"], s["net"]) for s in q["scenarios"]]
        self.assertEqual(rows, [
            ("0", str(2 * E18), str(104 * 10**16), str(4 * 10**16)),
            ("-0.30", str(14 * 10**17), str(104 * 10**16), str(4 * 10**16)),
            ("-0.50", str(E18), str(E18), "0"),
            ("-0.70", str(6 * 10**17), str(6 * 10**17), str(-4 * 10**17)),
        ])

    def test_floors_with_six_decimals(self):
        D = cli.decimal.Decimal
        q = cli.lender_quote(0.0123, 6, D("0.45"), D("1.5"), 7, 333)
        self.assertEqual(q["hypePerToken"], 5535 * 10**24)
        self.assertEqual(q["amount"], 15 * 10**17)
        self.assertEqual(q["count"], 271002710)
        self.assertEqual(q["countHuman"], "271.00271")
        self.assertEqual(q["principal"], 1499999999850000000)
        self.assertEqual(q["repayAmount"], 1549949999845005000)

    def test_repay_amount_rounds_up(self):
        self.assertEqual(cli.repay_amount(12345, 333), 12757)
        self.assertEqual(cli.repay_amount(10000, 400), 10400)
        self.assertEqual(cli.repay_amount(1, 1), 2)
        self.assertEqual(cli.repay_amount(0, 5000), 0)

    def test_path_decoding(self):
        h1 = {"t0": 100, "dt": 3600, "l0": 4096, "d": pack_path([0, 4096, -8192])}
        t0, dt, closes = cli.decode_path(h1)
        self.assertEqual((t0, dt, closes), (100, 3600, [2.0, 4.0, 1.0]))

    def test_history_keeps_last_30_days(self):
        h = cli.history(synthetic_h1(), 3, 0.52)
        self.assertEqual((h["closes"], h["step"], h["starts"], h["endedBelowK"]), (721, 72, 649, 72))
        self.assertEqual(h["from"], TS - 799 * 3600 + 79 * 3600)
        self.assertEqual(h["to"], TS)
        whole = cli.history(synthetic_h1(), 3, 0.52, window_days=40)
        self.assertEqual((whole["closes"], whole["starts"], whole["endedBelowK"]), (800, 728, 122))

    def test_command_human(self):
        chain = standard_chain()
        code, out, err = run(["quote-lender", "--token", "qtk", "--ltv", "0.5", "--days", "3", "--rate-bps", "400",
                              "--size-hype", "1"], chain, {"site_data.json": site_data()})
        self.assertEqual(code, 0, err)
        self.assertEqual(set(chain.tags), {hex(BLOCK)})
        self.assertIn(f"quote-lender QTK ({TOKEN_Q})", out)
        self.assertIn("hypePerToken  100000000000000 wei", out)
        self.assertIn("covers        10000 QTK", out)
        self.assertIn("K (repay)     1.040000 HYPE", out)
        self.assertIn("the price can fall 48.00%", out)
        self.assertIn("worst 7-day drop on record (60.00%) is deeper", out)
        self.assertIn("72 of 649 3-day starts ended below K (11.1%)", out)
        self.assertRegex(out, r"-70%\s+0\.600000\s+lender claims the count\s+0\.600000\s+-0\.400000")
        self.assertRegex(out, r"\+0%\s+2\.000000\s+borrower repays K\s+1\.040000\s+\+0\.040000")
        follow = ("python3 contracts/script/retain_cli.py build-tx create-offer --collateral " + TOKEN_Q +
                  " --hype-per-token-wei 100000000000000 --term-days 3 --rate-bps 400 --min-borrow-wei "
                  "10000000000000000 --amount-wei 1000000000000000000")
        self.assertIn(follow, out)
        self.assertIn("https://retaincount.xyz/#lend?token=QTK", out)
        lowered = out.lower()
        for word in ("ann" + "ual", "per year", "a year", "/yr"):
            self.assertNotIn(word, lowered)

    def test_command_json(self):
        code, out, _ = run(["quote-lender", "--token", TOKEN_Q, "--ltv", "0.5", "--days", "3", "--rate-bps", "400",
                            "--size-hype", "1", "--json"], standard_chain(), {"site_data.json": site_data()})
        self.assertEqual(code, 0)
        doc = json.loads(out)
        self.assertEqual(doc["hypePerToken"], "100000000000000")
        self.assertEqual(doc["repayAmount"], "1040000000000000000")
        self.assertEqual(doc["history"]["endedBelowK"], 72)
        self.assertEqual(doc["scenarios"][3]["net"], "-400000000000000000")
        self.assertEqual(doc["priceSnapshot"]["block"], BLOCK - 900)
        self.assertNotIn("vol", doc["token"])

    def test_command_guards(self):
        docs = {"site_data.json": site_data()}
        base = ["quote-lender", "--token", "QTK", "--days", "3", "--rate-bps", "400", "--size-hype", "1"]
        self.assertEqual(run(base + ["--ltv", "0.5", "--rpc-only"], standard_chain(), docs)[0], 1)
        self.assertEqual(run(["quote-lender", "--token", "ZZZ", "--ltv", "0.5", "--days", "3", "--rate-bps", "4",
                              "--size-hype", "1"], standard_chain(), docs)[0], 1)

        def argv(**change):
            opts = {"--token": "QTK", "--ltv": "0.5", "--days": "3", "--rate-bps": "400", "--size-hype": "1"}
            opts.update({"--" + k.replace("_", "-"): v for k, v in change.items()})
            return ["quote-lender"] + [x for kv in opts.items() for x in kv]

        self.assertEqual(run(argv(), standard_chain(), docs)[0], 0)
        for bad in ({"ltv": "0.96"}, {"ltv": "0.04"}, {"ltv": "abc"}, {"days": "5"}, {"rate_bps": "5001"},
                    {"rate_bps": "-1"}, {"size_hype": "0.009"}, {"size_hype": "1e3"}):
            self.assertEqual(run(argv(**bad), standard_chain(), docs)[0], 2, bad)

    def test_rpc_down_uses_site_decimals(self):
        def down(_payload):
            raise cli.CliError("cannot reach rpc.invalid: timed out")

        code, out, _ = run(["quote-lender", "--token", "QTK", "--ltv", "0.5", "--days", "3", "--rate-bps", "400",
                            "--size-hype", "1", "--json"], down, {"site_data.json": site_data()})
        self.assertEqual(code, 0)
        doc = json.loads(out)
        self.assertIsNone(doc["block"])
        self.assertIsNone(doc["token"]["decimalsOnChain"])
        self.assertEqual(doc["hypePerToken"], "100000000000000")
        self.assertTrue(any("could not read the chain" in x for x in doc["warnings"]))

    def test_chain_decimals_win(self):
        chain = standard_chain()
        chain.on(TOKEN_Q, data(S_DECIMALS), ret(w(6)))
        code, out, _ = run(["quote-lender", "--token", "QTK", "--ltv", "0.5", "--days", "3", "--rate-bps", "400",
                            "--size-hype", "1", "--json"], chain, {"site_data.json": site_data()})
        doc = json.loads(out)
        self.assertEqual(doc["token"]["decimals"], 6)
        self.assertEqual(doc["hypePerToken"], str(10**26))
        self.assertTrue(any("decimals" in x for x in doc["warnings"]))


# ---------------------------------------------------------------- build-tx

class BuildTxTest(unittest.TestCase):
    def build(self, argv, chain=None, expect=0):
        code, out, err = run(["build-tx"] + argv + ["--json"], chain if chain is not None else standard_chain())
        self.assertEqual(code, expect, err)
        return json.loads(out)

    def assert_cast(self, tx, gas="1500000000", signer="--ledger"):
        cast = tx["cast"]
        self.assertTrue(cast.startswith(f"cast send {tx['to']} '{tx['signature']}' "))
        self.assertIn(f"--gas-price {gas} --priority-gas-price 0 {signer}", cast)
        self.assertIn("--rpc-url https://rpc.elysium.kinetiq.xyz", cast)
        if tx["value"] != "0":
            self.assertIn(f"--value {tx['value']} ", cast)
        else:
            self.assertNotIn("--value", cast)
        flags = re.findall(r"(?<!\S)--[a-z-]+", cast)
        for flag in flags:
            self.assertNotRegex(flag, r"key|mnemonic|seed|password|keystore|account|unlocked")

    def test_create_offer(self):
        doc = self.build(["create-offer", "--collateral", TOKEN_B, "--hype-per-token-wei", "101845395502999",
                          "--term-days", "7", "--rate-bps", "400", "--min-borrow-wei", "10000000000000000",
                          "--amount-wei", "1000000000000000000"])
        self.assertEqual(len(doc["transactions"]), 1)
        tx = doc["transactions"][0]
        self.assertEqual(tx["to"], ESCROW)
        self.assertEqual(tx["value"], "1000000000000000000")
        self.assertEqual(tx["data"], data(S_CREATE, wa(TOKEN_B), w(101845395502999), w(7), w(400), w(10**16)))
        self.assertEqual(doc["warnings"], [])
        self.assertTrue(doc["unsigned"])
        self.assertFalse(doc["sent"])
        self.assert_cast(tx)
        self.assertIn(f"'createOffer(address,uint256,uint8,uint16,uint256)' {TOKEN_B} 101845395502999 7 400 "
                      "10000000000000000 --value 1000000000000000000", tx["cast"])

    def test_create_offer_rule_warnings(self):
        chain = standard_chain()
        chain.code[TOKEN_B] = "0x"
        doc = self.build(["create-offer", "--collateral", TOKEN_B, "--hype-per-token-wei", "0", "--term-days", "5",
                          "--rate-bps", "6000", "--min-borrow-wei", "1", "--amount-wei", "1"], chain)
        text = " ".join(doc["warnings"])
        for part in ("minimum offer", "--min-borrow-wei is below", "--hype-per-token-wei is 0", "--term-days 5",
                     "--rate-bps 6000", "has no code"):
            self.assertIn(part, text)
        self.assertEqual(len(doc["transactions"]), 1)

    def test_create_offer_offline_and_gas(self):
        doc = self.build(["create-offer", "--collateral", TOKEN_B, "--hype-per-token-wei", "5", "--term-days", "3",
                          "--rate-bps", "0", "--min-borrow-wei", "10000000000000000", "--amount-wei",
                          "20000000000000000", "--offline", "--signer", "trezor"], chain=no_network)
        self.assertIsNone(doc["block"])
        self.assert_cast(doc["transactions"][0], signer="--trezor")
        doc = self.build(["cancel-offer", "--offer-id", "3", "--signer", "interactive"],
                         standard_chain(base_fee=10**9))
        self.assertEqual(doc["gasPrice"], "2000000001")
        self.assert_cast(doc["transactions"][0], gas="2000000001", signer="--interactive")

    def test_borrow(self):
        chain = standard_chain()
        doc = self.build(["borrow", "--offer-id", "3", "--count-wei", str(BORROW_COUNT), "--min-principal-wei",
                          "10000000000000000"], chain)
        self.assertEqual(set(chain.tags), {hex(BLOCK)})
        self.assertEqual(len(doc["transactions"]), 2)
        approve, borrow = doc["transactions"]
        self.assertEqual((approve["step"], approve["to"], approve["value"]), (1, TOKEN_B, "0"))
        self.assertEqual(approve["data"], data(S_APPROVE, wa(ESCROW), w(BORROW_COUNT)))
        self.assertEqual((borrow["step"], borrow["to"], borrow["value"]), (2, ESCROW, "0"))
        self.assertEqual(borrow["data"], data(S_BORROW, w(3), w(BORROW_COUNT), w(10**16)))
        self.assertEqual(doc["quote"]["principal"], str(2 * 10**17))
        self.assertTrue(doc["quote"]["valid"])
        self.assertEqual(doc["warnings"], [])
        for tx in doc["transactions"]:
            self.assert_cast(tx)

    def test_borrow_checks_with_from(self):
        chain = standard_chain()
        chain.on(TOKEN_B, data(S_BALANCE, wa(BORROWER)), ret(w(5 * 10**21)))
        chain.on(TOKEN_B, data(S_ALLOWANCE, wa(BORROWER), wa(ESCROW)), ret(w(0)))
        chain.sim(BORROWER, TOKEN_B, data(S_APPROVE, wa(ESCROW), w(BORROW_COUNT)), 0, ret(w(1)))
        chain.sim(BORROWER, ESCROW, data(S_BORROW, w(3), w(BORROW_COUNT), w(10**16)), 0,
                  revert(E_ERC20_ALLOWANCE, wa(ESCROW), w(0), w(BORROW_COUNT)))
        doc = self.build(["borrow", "--offer-id", "3", "--count-wei", str(BORROW_COUNT), "--min-principal-wei",
                          "10000000000000000", "--from", BORROWER], chain)
        checks = {c["check"]: c for c in doc["checks"]}
        self.assertTrue(checks["collateral balance"]["ok"])
        self.assertTrue(checks["simulate step 1 (approve)"]["ok"])
        self.assertIsNone(checks["simulate step 2 (borrow)"]["ok"])
        self.assertEqual(doc["warnings"], [])
        chain.on(TOKEN_B, data(S_ALLOWANCE, wa(BORROWER), wa(ESCROW)), ret(w(BORROW_COUNT)))
        chain.sim(BORROWER, ESCROW, data(S_BORROW, w(3), w(BORROW_COUNT), w(10**16)), 0,
                  revert(E_INSUFFICIENT_LIQUIDITY))
        doc = self.build(["borrow", "--offer-id", "3", "--count-wei", str(BORROW_COUNT), "--min-principal-wei",
                          "10000000000000000", "--from", BORROWER], chain)
        self.assertTrue(any("InsufficientLiquidity()" in x for x in doc["warnings"]))
        self.assertEqual(len(doc["transactions"]), 2)

    def test_borrow_closed_offer_warns_but_builds(self):
        chain = standard_chain()
        chain.on(LENS, data(S_QUOTE_BORROW, w(2), w(10**21)), ret(w(0), w(1457464514816390000), w(1), w(1)))
        code, out, _ = run(["build-tx", "borrow", "--offer-id", "2", "--count-wei", str(10**21),
                            "--min-principal-wei", "10000000000000000"], chain)
        self.assertEqual(code, 0)
        self.assertIn("WARNING: offer 2 is closed", out)
        self.assertIn("(InsufficientLiquidity)", out)
        self.assertIn("step 2 of 2", out)
        self.assertIn("These transactions are unsigned and nothing was sent.", out)

    def test_borrow_offline_and_missing(self):
        doc = self.build(["borrow", "--offer-id", "3", "--count-wei", "7", "--min-principal-wei", "0", "--offline",
                          "--collateral", TOKEN_B], chain=no_network)
        self.assertEqual(doc["transactions"][0]["to"], TOKEN_B)
        self.assertEqual(run(["build-tx", "borrow", "--offer-id", "3", "--count-wei", "7", "--min-principal-wei", "0",
                              "--offline"])[0], 2)
        self.assertEqual(run(["build-tx", "borrow", "--offer-id", "9", "--count-wei", "7", "--min-principal-wei",
                              "0"], standard_chain())[0], 1)
        self.assertEqual(run(["build-tx", "borrow", "--offer-id", "3", "--count-wei", "7", "--min-principal-wei",
                              "0", "--collateral", TOKEN_A], standard_chain())[0], 1)

    def test_repay(self):
        doc = self.build(["repay", "--loan-id", "2"])
        tx = doc["transactions"][0]
        self.assertEqual((len(doc["transactions"]), tx["to"], tx["value"]), (1, ESCROW, "993002732607433027"))
        self.assertEqual(tx["data"], data(S_REPAY, w(2)))
        self.assert_cast(tx)
        self.assertEqual(doc["warnings"], [])
        doc = self.build(["repay", "--loan-id", "3", "--from", OTHER], self.with_sim(standard_chain(), S_REPAY, 3))
        text = " ".join(doc["warnings"])
        self.assertIn("LoanMatured", text)
        self.assertIn("Unauthorized", text)
        self.assertEqual(len(doc["transactions"]), 1)
        self.assertEqual(run(["build-tx", "repay", "--loan-id", "9"], standard_chain())[0], 1)
        self.assertEqual(run(["build-tx", "repay", "--loan-id", "2", "--offline"])[0], 2)

    def with_sim(self, chain, sel, loan_id, sender=OTHER, value=1039999999874317571):
        chain.sim(sender, ESCROW, data(sel, w(loan_id)), value, revert("344367e9"))
        return chain

    def test_cancel_and_claim(self):
        doc = self.build(["cancel-offer", "--offer-id", "2"])
        self.assertEqual(doc["transactions"][0]["data"], data(S_CANCEL, w(2)))
        self.assertTrue(any("nothing left to cancel" in x for x in doc["warnings"]))
        doc = self.build(["claim-default", "--loan-id", "3"])
        tx = doc["transactions"][0]
        self.assertEqual((tx["data"], tx["value"], tx["to"]), (data(S_CLAIM, w(3)), "0", ESCROW))
        self.assertEqual(doc["warnings"], [])
        doc = self.build(["claim-default", "--loan-id", "2"])
        self.assertTrue(any("LoanNotMatured" in x for x in doc["warnings"]))
        doc = self.build(["claim-default", "--loan-id", "5", "--offline"], chain=no_network)
        self.assertEqual(doc["transactions"][0]["data"], data(S_CLAIM, w(5)))
        self.assertEqual(run(["build-tx", "cancel-offer", "--offer-id", "9"], standard_chain())[0], 1)

    def test_reserve_roll(self):
        chain = standard_chain(reservation2=NO_RESERVATION)
        doc = self.build(["reserve-roll", "--loan-id", "2", "--line-id", "1"], chain)
        self.assertEqual(set(chain.tags), {hex(BLOCK)})
        approve, reserve = doc["transactions"]
        self.assertEqual((approve["to"], approve["value"]), (RETAIN, "0"))
        self.assertEqual(approve["data"], data(S_APPROVE, wa(ESCROW), w(ROLL_QUOTE["retainDeposit"])))
        self.assertEqual((reserve["to"], reserve["value"]), (ESCROW, str(ROLL_QUOTE["commitmentFee"])))
        self.assertEqual(reserve["data"], data(S_RESERVE, w(2), w(1)))
        self.assertEqual(doc["warnings"], [])
        for tx in doc["transactions"]:
            self.assert_cast(tx)

    def test_reserve_roll_not_reservable(self):
        chain = standard_chain()
        chain.on(LENS, data(S_QUOTE_ROLL, w(2), w(1)), roll_ret(reservable=0))
        doc = self.build(["reserve-roll", "--loan-id", "2", "--line-id", "1"], chain)
        self.assertTrue(any("AlreadyReserved" in x for x in doc["warnings"]))
        self.assertEqual(len(doc["transactions"]), 2)
        self.assertEqual(run(["build-tx", "reserve-roll", "--loan-id", "2", "--line-id", "7"], standard_chain())[0], 1)

    def test_execute_roll(self):
        chain = standard_chain()
        chain.on(LENS, data(S_QUOTE_ROLL, w(2), w(1)), roll_ret(executable=1))
        doc = self.build(["execute-roll", "--loan-id", "2"], chain)
        tx = doc["transactions"][0]
        self.assertEqual((len(doc["transactions"]), tx["to"], tx["value"]), (1, ESCROW, str(ROLL_QUOTE["topUp"])))
        self.assertEqual(tx["data"], data(S_EXECUTE, w(2)))
        self.assertEqual(doc["quote"]["lineId"], 1)
        self.assertEqual(doc["warnings"], [])
        self.assert_cast(tx)
        code, out, err = run(["build-tx", "execute-roll", "--loan-id", "3"], standard_chain())
        self.assertEqual(code, 1)
        self.assertIn("no reservation", err)
        self.assertNotIn("cast send", out)

    def test_strict_inputs(self):
        good = ["create-offer", "--collateral", TOKEN_B, "--hype-per-token-wei", "1", "--term-days", "7",
                "--rate-bps", "400", "--min-borrow-wei", "1", "--amount-wei", "1", "--offline"]
        self.assertEqual(run(["build-tx"] + good)[0], 0)
        swaps = {"--collateral": ["0x1234", TOKEN_B.upper(), "0x" + "b2" * 19 + "g2"],
                 "--hype-per-token-wei": ["1e18", "-1", "0x10", str(2**256)],
                 "--term-days": ["256", "7.0"], "--rate-bps": ["65536"], "--amount-wei": [" 1", "1_000"]}
        for flag, values in swaps.items():
            for value in values:
                argv = list(good)
                argv[argv.index(flag) + 1] = value
                self.assertEqual(run(["build-tx"] + argv)[0], 2, (flag, value))
        argv = list(good)
        argv[argv.index("--collateral") + 1] = "0x063F7Cc5339f92a5FD7BaF3D22233044FdA1F327"
        doc = json.loads(run(["build-tx"] + argv + ["--json"])[1])
        self.assertEqual(doc["transactions"][0]["args"][0]["value"], "0x063f7cc5339f92a5fd7baf3d22233044fda1f327")
        argv[argv.index("--collateral") + 1] = "0x063F7cc5339f92a5FD7BaF3D22233044FdA1F327"  # one letter flipped
        self.assertEqual(run(["build-tx"] + argv)[0], 2)

    def test_human_output_says_unsigned(self):
        code, out, _ = run(["build-tx", "repay", "--loan-id", "2"], standard_chain())
        self.assertEqual(code, 0)
        self.assertIn(f"block {BLOCK}", out.splitlines()[0])
        self.assertIn(utc(TS), out.splitlines()[0])
        self.assertIn("step 1 of 1", out)
        self.assertIn("These transactions are unsigned and nothing was sent.", out)


# ---------------------------------------------------------------- live, read-only

@unittest.skipUnless(os.environ.get("RETAIN_LIVE") == "1", "set RETAIN_LIVE=1 to read Elysium mainnet")
class LiveReadOnlyTest(unittest.TestCase):
    def run_live(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(list(argv) + ["--json"], out=out, err=err)
        return code, json.loads(out.getvalue()), err.getvalue()

    def test_status(self):
        code, doc, _ = self.run_live("status")
        self.assertEqual(code, 0)
        self.assertEqual(doc["chainId"], 99901)
        self.assertEqual(doc["protocol"]["escrow"], ESCROW)
        self.assertEqual(doc["protocol"]["cellImpl"], IMPL)
        self.assertGreater(doc["block"]["number"], 0)

    def test_offers_all(self):
        code, doc, _ = self.run_live("offers", "--all")
        self.assertEqual(code, 0)
        self.assertEqual(len(doc["offers"]), doc["offerCount"])
        self.assertTrue(all(o["state"] in ("OPEN", "FILLED", "CANCELLED", "CLOSED") for o in doc["offers"]))
        self.assertNotIn("source", json.dumps(doc))

    def test_loans(self):
        code, doc, _ = self.run_live("loans")
        self.assertEqual(code, 0)
        self.assertEqual(len(doc["loans"]), doc["loanCount"])

    def test_verify_3_and_7(self):
        for loan_id in ("3", "7"):
            code, doc, _ = self.run_live("verify", loan_id)
            self.assertEqual(code, 0, doc.get("reason"))
            self.assertTrue(doc["pass"])
            self.assertEqual(doc["loan"]["cellCodeBytes"], 45)

    def test_quote_lender_montra(self):
        code, doc, _ = self.run_live("quote-lender", "--token", "MONTRA", "--ltv", "0.45", "--days", "7", "--rate-bps",
                                "400", "--size-hype", "1.0")
        self.assertEqual(code, 0)
        self.assertGreater(int(doc["hypePerToken"]), 0)
        self.assertEqual(doc["token"]["decimalsOnChain"], 18)
        self.assertEqual(len(doc["scenarios"]), 4)

    def test_build_borrow(self):
        code, doc, _ = self.run_live("build-tx", "borrow", "--offer-id", "2", "--count-wei", "1000000000000000000000",
                                "--min-principal-wei", "10000000000000000")
        self.assertEqual(code, 0)
        self.assertEqual([t["data"][:10] for t in doc["transactions"]], ["0x" + S_APPROVE, "0x" + S_BORROW])
        self.assertFalse(doc["sent"])


if __name__ == "__main__":
    unittest.main()
