#!/usr/bin/env python3
"""Verify a creation receipt, initcode, and complete deployed runtime."""
import argparse
import http.client
import json
import re
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

CHAIN_ID = 99901
ARTIFACTS = Path(__file__).resolve().parents[1] / 'out'
ADDRESS = re.compile(r'0x[0-9a-fA-F]{40}\Z')
HASH = re.compile(r'0x[0-9a-fA-F]{64}\Z')
TOKEN_SELECTOR = '0xdc6d0271'


class VerificationError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise VerificationError(message)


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


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Rpc:
    def __init__(self, url):
        parsed = urlsplit(url)
        require(parsed.scheme in ('http','https') and parsed.hostname and not parsed.username,
                'provide a valid HTTP RPC URL')
        self.url = url
        self.opener = urllib.request.build_opener(HTTP(), HTTPS(), NoRedirect())

    def request(self, method, *params):
        payload = json.dumps(dict(jsonrpc='2.0', id=1, method=method, params=params)).encode()
        request = urllib.request.Request(self.url,payload,{'Content-Type':'application/json','User-Agent':'retain-verify/1.0'})
        with self.opener.open(request,timeout=45) as response:
            value = json.load(response)
        require('error' not in value, f'{method} returned an RPC error')
        require('result' in value and value['result'] is not None, f'{method} has no result')
        return value['result']


def bytes_hex(value):
    require(isinstance(value,str) and re.fullmatch(r'0x(?:[0-9a-fA-F]{2})*',value), 'invalid hex bytes')
    return bytes.fromhex(value[2:])


def address(value):
    require(isinstance(value,str) and ADDRESS.fullmatch(value), 'invalid address')
    return value.lower()


def artifact(path):
    with path.open() as stream:
        return json.load(stream)


def create_address(sender, nonce):
    result = subprocess.run(['cast','compute-address',sender,'--nonce',str(nonce)],
                            capture_output=True,text=True,check=True)
    candidates = re.findall(r'0x[0-9a-fA-F]{40}\b',result.stdout)
    require(len(candidates)==1, 'could not derive CREATE address')
    return address(candidates[0])


def constructor(art, supplied):
    encoded = bytes_hex(supplied)
    declarations = [item['inputs'] for item in art['abi'] if item['type']=='constructor']
    inputs = declarations[0] if declarations else []
    require(len(encoded)==32*len(inputs), 'constructor argument length mismatch')
    values = {}
    for i, field in enumerate(inputs):
        word = encoded[i*32:(i+1)*32]
        name = field['name'].strip('_')
        if field['type']=='address':
            require(word[:12]==bytes(12), 'noncanonical constructor address')
        else:
            require(field['type']=='uint256', 'unsupported constructor input type')
        require(name and name not in values, 'constructor input names are ambiguous')
        values[name] = word
    return encoded,values


def equal(actual, expected, label):
    require(len(actual)==len(expected), f'{label} length mismatch ({len(actual)} vs {len(expected)} bytes)')
    mismatch = next((i for i, pair in enumerate(zip(actual,expected)) if pair[0]!=pair[1]),None)
    require(mismatch is None, f'{label} mismatch at byte {mismatch}')


def runtime(art, name, values):
    deployed = art['deployedBytecode']
    code = bytearray(bytes_hex(deployed['object']))
    refs = deployed.get('immutableReferences',{})
    declarations = [node for node in art['ast']['nodes'] if node.get('nodeType')=='ContractDefinition' and node['name']==name]
    require(len(declarations)==1, 'artifact contract declaration missing')
    ids = {str(node['id']):node['name'] for node in declarations[0]['nodes'] if node.get('mutability')=='immutable'}
    require(set(ids)==set(refs), 'artifact immutable layout is incomplete')
    written = set()
    names = []
    for ident, locations in refs.items():
        variable = ids[ident]
        require(variable in values and locations, f'no value or locations for immutable {variable}')
        word = values[variable]
        for ref in locations:
            start,length = ref['start'],ref['length']
            end = start+length
            require(0<=start<end<=len(code) and length==len(word), 'invalid immutable location')
            offsets = set(range(start,end))
            require(not (offsets & written) and code[start:end]==bytes(length), 'invalid immutable placeholder')
            code[start:end] = word
            written.update(offsets)
        names.append(variable)
    return bytes(code),sorted(names)


def address_word(who):
    return bytes(12)+bytes_hex(address(who))


def verify(args):
    target = address(args.address)
    require(HASH.fullmatch(args.creation_tx), 'invalid creation transaction hash')
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*',args.contract), 'invalid contract name')
    art = artifact(args.artifact or args.artifacts/f'{args.contract}.sol/{args.contract}.json')
    encoded,values = constructor(art,args.constructor_args)
    initcode = bytes_hex(art['bytecode']['object'])+encoded
    rpc = Rpc(args.rpc_url)
    require(int(rpc.request('eth_chainId'),16)==CHAIN_ID, 'unexpected chain')
    tx = rpc.request('eth_getTransactionByHash',args.creation_tx)
    receipt = rpc.request('eth_getTransactionReceipt',args.creation_tx)
    sender = address(tx['from'])
    require(tx['to'] is None and int(receipt['status'],16)==1 and address(receipt['contractAddress'])==target,
            'transaction is not a successful creation of the supplied address')
    require(tx['hash'].lower()==args.creation_tx.lower()==receipt['transactionHash'].lower()
            and tx['blockHash'].lower()==receipt['blockHash'].lower() and address(receipt['from'])==sender,
            'transaction and receipt do not identify the same creation')
    require(create_address(sender,int(tx['nonce'],16))==target, 'creation sender and nonce do not derive the address')
    equal(bytes_hex(tx['input']),initcode,'creation bytes')

    pin = rpc.request('eth_getBlockByNumber','latest',False)
    tag = pin['number']
    values['tokenSetter'] = address_word(sender)
    child = None
    if {'retainToken','retainPerHype','lenderLineBond'} <= set(values):
        child = create_address(target,1)
        values['cellImpl'] = address_word(child)
    expected, names = runtime(art,args.contract,values)
    equal(bytes_hex(rpc.request('eth_getCode',target,tag)),expected,'runtime bytes')
    lines = [f'{args.contract}: {len(initcode)} creation bytes, {len(expected)} runtime bytes',
             f'Immutables: {", ".join(names) or "none"}']
    if child:
        cell_path = args.cell_artifact or args.artifacts/'RetainCell.sol/RetainCell.json'
        cell_code, cell_names = runtime(artifact(cell_path),'RetainCell',{'escrow':address_word(target)})
        equal(bytes_hex(rpc.request('eth_getCode',child,tag)),cell_code,'cell implementation runtime bytes')
        lines.append(f'RetainCell: {len(cell_code)} runtime bytes ({", ".join(cell_names)}) at {child}')
    escrow = target if child else '0x'+values['escrow'][-20:].hex() if 'escrow' in values else None
    if escrow:
        selector = art['methodIdentifiers'].get('retainToken()',TOKEN_SELECTOR)
        output = bytes_hex(rpc.request('eth_call',{'to':escrow,'data':'0x'+selector.removeprefix('0x')},tag))
        require(len(output)==32 and output[:12]==bytes(12), 'invalid retainToken return')
        lines.append(f'retainToken: 0x{output[-20:].hex()}')
    require(rpc.request('eth_getBlockByNumber',tag,False)['hash']==pin['hash'], 'verification block changed')
    print('\n'.join([*lines,f'PASS at block {int(tag,16)}']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('contract')
    parser.add_argument('address')
    parser.add_argument('creation_tx')
    parser.add_argument('constructor_args')
    parser.add_argument('--rpc-url',required=True)
    parser.add_argument('--artifacts',type=Path,default=ARTIFACTS)
    parser.add_argument('--artifact',type=Path)
    parser.add_argument('--cell-artifact',type=Path)
    args = parser.parse_args()
    try:
        verify(args)
    except VerificationError as error:
        print(f'FAIL: {error}',file=sys.stderr)
        return 1
    except (OSError,ValueError,TypeError,KeyError,subprocess.CalledProcessError) as error:
        print(f'FAIL: could not read verification inputs ({type(error).__name__})',file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
