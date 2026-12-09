#!/usr/bin/env python3
"""Verify a loan's 45-byte EIP-1167 cell bytecode and collateral balance on Elysium (chain 99901)."""
import argparse
import http.client
import json
import socket
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

CHAIN_ID = 99901
DEFAULT_RPC = "https://rpc.elysium.kinetiq.xyz"
DEFAULT_ESCROW = "0x1c3ad48dedf52fd1ea547535ebaada89eebec81d"
DEFAULT_CELL_IMPL = "0xda2034cb9ddcf713da41a36a86a588987b9b5f55"
LOANS_SELECTOR = "0xe1ec3c68"  # loans(uint256)
BALANCE_OF_SELECTOR = "0x70a08231"  # balanceOf(address)
STATUS_NAMES = {0: "NONE", 1: "ACTIVE", 2: "REPAID", 3: "DEFAULTED"}


def ipv4(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    target = socket.getaddrinfo(*address, socket.AF_INET, socket.SOCK_STREAM)[0][4]
    return socket.create_connection(target, timeout, source_address)


class IPv4HTTP(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = ipv4


class IPv4HTTPS(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = ipv4


class HTTP(urllib.request.HTTPHandler):
    def http_open(self, request):
        return self.do_open(IPv4HTTP, request)


class HTTPS(urllib.request.HTTPSHandler):
    def https_open(self, request):
        return self.do_open(IPv4HTTPS, request, context=self._context)


def rpc_call(url, method, *params):
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("invalid RPC URL")
    opener = urllib.request.build_opener(HTTP(), HTTPS())
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": list(params)}).encode()
    for attempt in range(5):
        req = urllib.request.Request(
            url,
            payload,
            {"Content-Type": "application/json", "User-Agent": "retain-verify-cell/1.0"},
        )
        try:
            with opener.open(req, timeout=30) as resp:
                data = json.load(resp)
            break
        except urllib.error.HTTPError as err:
            if err.code == 429 and attempt < 4:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
    if "error" in data:
        raise RuntimeError(f"{method} failed: {data['error']}")
    return data["result"]


def decode_word(raw, index):
    return int(raw[index * 64 : (index + 1) * 64], 16)


def decode_addr(raw, index):
    return "0x" + raw[index * 64 + 24 : (index + 1) * 64].lower()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("loan_id", type=int, help="Loan ID to verify (starts at 1)")
    parser.add_argument("--rpc-url", default=DEFAULT_RPC)
    parser.add_argument("--escrow", default=DEFAULT_ESCROW)
    parser.add_argument("--cell-impl", default=DEFAULT_CELL_IMPL)
    args = parser.parse_args()

    if args.loan_id <= 0:
        sys.exit("loan_id must be >= 1")

    chain_id = int(rpc_call(args.rpc_url, "eth_chainId"), 16)
    if chain_id != CHAIN_ID:
        sys.exit(f"expected chain {CHAIN_ID}, got {chain_id}")

    block = int(rpc_call(args.rpc_url, "eth_blockNumber"), 16)
    calldata = LOANS_SELECTOR + f"{args.loan_id:064x}"
    raw_loan = rpc_call(args.rpc_url, "eth_call", {"to": args.escrow, "data": calldata}, "latest")
    if not raw_loan.startswith("0x") or len(raw_loan) < 2 + 8 * 64:
        sys.exit(f"unexpected loans({args.loan_id}) return data")
    body = raw_loan[2:]

    borrower = decode_addr(body, 0)
    status = decode_word(body, 1)
    maturity = decode_word(body, 2)
    lender = decode_addr(body, 3)
    collateral = decode_addr(body, 4)
    cell = decode_addr(body, 5)
    count = decode_word(body, 6)
    repay_amount = decode_word(body, 7)

    if status == 0:
        sys.exit(f"loan {args.loan_id} does not exist")

    expected_runtime = "0x363d3d373d3d3d363d73" + args.cell_impl.lower().removeprefix("0x") + "5af43d82803e903d91602b57fd5bf3"
    actual_runtime = rpc_call(args.rpc_url, "eth_getCode", cell, "latest").lower()
    if actual_runtime != expected_runtime:
        sys.exit(f"cell runtime mismatch for {cell}: got {actual_runtime}")

    bal_data = BALANCE_OF_SELECTOR + "000000000000000000000000" + cell.removeprefix("0x")
    raw_bal = rpc_call(args.rpc_url, "eth_call", {"to": collateral, "data": bal_data}, "latest")
    cell_balance = int(raw_bal, 16)

    if status == 1 and cell_balance < count:
        sys.exit(f"active loan {args.loan_id} cell balance {cell_balance} < sealed count {count}")

    print(f"Loan #{args.loan_id} ({STATUS_NAMES.get(status, status)}) at block {block}")
    print(f"  borrower:   {borrower}")
    print(f"  lender:     {lender}")
    print(f"  collateral: {collateral}")
    print(f"  cell:       {cell} (45 bytes, EIP-1167 exact match)")
    print(f"  count:      {count} wei")
    print(f"  balance:    {cell_balance} wei")
    print(f"  repay:      {repay_amount} wei")
    print(f"  maturity:   {maturity}")
    print("PASS")


if __name__ == "__main__":
    main()
