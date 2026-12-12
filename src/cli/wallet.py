import pexpect
import json
import requests
import psutil
import binascii
import random
import re
import platform
import shutil
from time import sleep 
from os import path, remove, chdir, mkdir  
from importlib import import_module

from urllib.parse import urlparse
from urllib3.exceptions import NewConnectionError
from grpc import RpcError, StatusCode
import grpc
from json.decoder import JSONDecodeError 
import subprocess

from conf.meile_config import MeileGuiConfig
from typedef.konstants import IBCTokens, ConfParams, HTTParams, MEILE_PLAN_WALLET, Arch, TextStrings, NodeKeys
from adapters import HTTPRequests, DNSRequests
from cli.v2ray import V2RayHandler, V2RayConfiguration, V2RayFragmentConfiguration
from cli.sentinel import disconnect
from helpers.wireguard import WgKey, is_amnezia_config
from helpers.xray import is_xray_config
from helpers.helpers import resolve_address, natural_gateway, wait_for_tunnel_iface

import base64
import bcrypt
from jwcrypto import jwe, jwk
import uuid
import configparser
import socket
import bech32
from bip_utils import Bip39SeedGenerator, Bip44, Bip44Coins
#from sentinel_protobuf.sentinel.subscription.v2.msg_pb2 import MsgCancelRequest, MsgCancelResponse

import mospy
from mospy import Transaction
from sentinel_protobuf.cosmos.base.v1beta1.coin_pb2 import Coin
from google.protobuf.any_pb2 import Any as ProtoAny

from sentinel_protobuf.sentinel.types.v1.price_pb2 import Price
from sentinel_sdk.sdk import SDKInstance
from sentinel_sdk.types import NodeType, TxParams, Status
from sentinel_sdk.utils import search_attribute
from mnemonic import Mnemonic
from keyrings.cryptfile.cryptfile import CryptFileKeyring
import ecdsa
import hashlib
from requests.exceptions import ReadTimeout
import string
from treelib import  Tree

MeileConfig = MeileGuiConfig()
gsudo       = path.join(MeileConfig.BASEBINDIR, 'gsudo.exe')
sentinel_connect_bash          = path.join(ConfParams.KEYRINGDIR, "bin/sentinel-connect.sh")
asentinel_connect_bash         = path.join(ConfParams.KEYRINGDIR, "bin/asentinel-connect.sh")
v2ray_tun2routes_connect_bash  = path.join(ConfParams.KEYRINGDIR, "bin/tun2routes.sh")

max_workers = 5

# Every connect() keeps the credentials it fetched under the id of the session
# they belong to, so the Sessions screen can bring that session up again
# without creating (and paying for) a new one (see
# HandleWalletFunctions.store_session_config / reconnect).
SESSION_CONFIGS_DIR = path.join(MeileConfig.BASEDIR, "configs")

class HandleWalletFunctions():
    connected =  {'v2ray_pid' : None, 'result' : False, 'status' : None}
    wg_process = None # Used to Poll in case user quits with disconnecting
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        
        CONFIG = MeileConfig.read_configuration(MeileConfig.CONFFILE)
        self.GRPC = CONFIG['network'].get('grpc', HTTParams.GRPC)
        self.sdk = None
        self.returncode = None
        self.connected = {"v2ray_pid" : None, "result" : False, "status" : None, "session_id" : None}
        
        # Migrate existing wallet to v2
        address = CONFIG['wallet'].get('address', None)
        
        #version = int(TextStrings.VERSION.replace('v','').replace('.',''))
        
        # Don't try to migrate if just starting app for first time
        #if address and version < 200:
        #    print("Migrating Wallet...")
        #    self.__migrate_wallets()
        
    @staticmethod
    def decode_jwt_file(fpath: str, password: str) -> dict:
        encrypted_jwe = open(fpath).read()
        jwkey = {'kty': 'oct', 'k': base64.b64encode(password.encode()).decode("utf-8")}
        jwetoken = jwe.JWE()
        jwetoken.deserialize(encrypted_jwe)
        jwetoken.decrypt(jwk.JWK(**jwkey))
        return json.loads(jwetoken.payload)

    @staticmethod
    def decode_wallet_record(data: bytes) -> dict:
        # First byte, padding
        data = data[1:]
        # Prefix keyname: \r\xad\x15=\n
        data = data.removeprefix(b"\r\xad\x15=\n")
        # Another, padding
        data = data[1:]
        # Key name until: \x12&\xebZ\xe9\x87!
        keyname = data[:(data.find(b"\x12&\xebZ\xe9\x87!"))]
        data = data.removeprefix(keyname + b"\x12&\xebZ\xe9\x87!")
        pubkey = data[:33]
        data = data.removeprefix(pubkey)
        # Padding privatekey \x1a%\xe1\xb0\xf7\x9b
        data = data.removeprefix(b"\x1a%\xe1\xb0\xf7\x9b ")
        privkey = data[:32]
        data = data.removeprefix(privkey)
        curve = data[2:].decode()

        s = hashlib.new("sha256", pubkey).digest()
        r = hashlib.new("ripemd160", s).digest()

        hex_address = r.hex()
        account_address = bech32.bech32_encode("sent", bech32.convertbits(r, 8, 5))

        pubkey = base64.b64encode(pubkey).decode()
        privkey = privkey.hex()
        keyname = keyname.decode()

        return {
            "keyname": keyname,
            "pubkey": pubkey,
            "hex_address": hex_address,
            "account_address": account_address,
            "privkey": privkey,
            "curve": curve,
        }
        
    # The genius of Tkd-Alex
    def __migrate_wallets(self):    
        CONFIG = MeileConfig.read_configuration(MeileConfig.CONFFILE)
        PASSWORD = CONFIG['wallet'].get('password', '')
        KEYNAME = CONFIG['wallet'].get('keyname', '')

        kr = self.__keyring(PASSWORD)
        if kr.get_password("meile-gui", KEYNAME) is not None:  # TODO: very ungly
            # Wallet was already migrated because exist a valid keyname in our keyring
            return

        # For each key record, we actually write 2 items:
        # - one with key `<uid>.info`, with Data = the serialized protobuf key
        # - another with key `<addr_as_hex>.address`, with Data = the uid (i.e. the key name)
        # https://github.com/cosmos/cosmos-sdk/blob/main/crypto/keyring/keyring.go

        # We have two way to export private key:
        # 1. Decode `<uid>.info` and then, assuming the curve is secp256k1, .replace(b"\"\tsecp256k1", b"")[-32:]
        # 2. Follow me.

        # First all check if the keyring has a valid key-hash file and if the hash can be compared with our password
        keyhash_fpath = path.join(ConfParams.KEYRINGDIR, "keyring-file", "keyhash")
        if path.isfile(keyhash_fpath):
            keyhash = open(keyhash_fpath, "r").read()
            if bcrypt.checkpw(PASSWORD.encode(), keyhash.strip().encode()) is True:
                # Search for `<uid>.info` / keyname .info file
                keyname_dotinfo = path.join(ConfParams.KEYRINGDIR, "keyring-file", f"{KEYNAME}.info")
                if path.isfile(keyname_dotinfo) is True:
                    payload = HandleWalletFunctions.decode_jwt_file(keyname_dotinfo, PASSWORD)

                    # Double verify, we could also remove this assert
                    assert payload.get('Key', None) == f"{KEYNAME}.info"
                    data = payload["Data"]
                    data = base64.b64decode(data)

                    wallet_record = HandleWalletFunctions.decode_wallet_record(data)
                    # Double verify, we could also remove this assert
                    assert wallet_record["keyname"] == KEYNAME

                    hex_address = wallet_record["hex_address"]

                    # Anothe double verification, let's find the `<addr_as_hex>.address` and verify if data match with our uuid
                    hex_address_fpath = path.join(ConfParams.KEYRINGDIR, "keyring-file", f"{hex_address}.address")
                    if path.isfile(hex_address_fpath) is True:
                        payload = HandleWalletFunctions.decode_jwt_file(hex_address_fpath, PASSWORD)
                        # Double verify, we could also remove this assert
                        assert payload.get('Key', None) == f"{hex_address}.address"

                        data = payload["Data"]
                        data = base64.b64decode(data)
                        # Double verify, we could also remove this assert
                        assert data.decode() == f"{KEYNAME}.info"

                        # TODO: just for debugging purpose
                        privkey = wallet_record["privkey"]
                        del wallet_record["privkey"]
                        print(wallet_record)

                        kr.set_password("meile-gui", KEYNAME, privkey)
                    else:
                        print(f"{hex_address}.address doesn't exist")
                else:
                    print(f"{KEYNAME}.info doesn't exist")
            else:
                print("bcrypt hash doesn't match")
        else:
            print(f"{keyhash_fpath} doesn't exist")

        
    def __keyring(self, keyring_passphrase: str):
        kr = CryptFileKeyring()
        kr.filename = "keyring.cfg"
        # print(ConfParams.KEYRINGDIR)
        kr.file_path = path.join(ConfParams.KEYRINGDIR, kr.filename)
        # print(kr.file_path)
        kr.keyring_key = keyring_passphrase
        return kr
    
    def __destroy_keyring(self):
        file_path = path.join(ConfParams.KEYRINGDIR, "keyring.cfg")
        if path.isfile(file_path):
            remove(file_path)
            
    def create(self, wallet_name, keyring_passphrase, seed_phrase = None):
        # Credtis: https://github.com/ctrl-Felix/mospy/blob/master/src/mospy/utils.py
        self.__destroy_keyring()
        
        if seed_phrase is None:
            seed_phrase = Mnemonic("english").generate(strength=256)
            
        seed_bytes = Bip39SeedGenerator(seed_phrase).Generate()
        bip44_def_ctx = Bip44.FromSeed(seed_bytes, Bip44Coins.COSMOS).DeriveDefaultPath()

        privkey_obj = ecdsa.SigningKey.from_string(bip44_def_ctx.PrivateKey().Raw().ToBytes(), curve=ecdsa.SECP256k1)
        pubkey  = privkey_obj.get_verifying_key()
        s = hashlib.new("sha256", pubkey.to_string("compressed")).digest()
        r = hashlib.new("ripemd160", s).digest()
        five_bit_r = bech32.convertbits(r, 8, 5)
        account_address = bech32.bech32_encode("sent", five_bit_r)

        # Create a class of separated method for keyring please
        kr = self.__keyring(keyring_passphrase)
        kr.set_password("meile-gui", wallet_name, bip44_def_ctx.PrivateKey().Raw().ToBytes().hex())

        return {
            'address': account_address,
            'seed': seed_phrase
        }
        
    def generate_random_strings(self):
        characters = string.ascii_letters + string.digits
        length = random.randint(10, 53)
        wallet_name = ''.join(random.choices(characters, k=length))
        password = ''.join(random.choices(characters, k=length))
        return (wallet_name, password)
    # May implement in the future    
    """
    def subscribe_toplan(self, KEYNAME, plan_id, DENOM, amount_required):
        if not KEYNAME:
            return (False, 1337)

        CONFIG = MeileConfig.read_configuration(MeileConfig.CONFFILE)
        PASSWORD = CONFIG['wallet'].get('password', '')

        # self.RPC = CONFIG['network'].get('rpc', HTTParams.RPC)
        # self.GRPC = CONFIG['network'].get('grpc', HTTParams.GRPC)
        # grpcaddr, grpcport = urlparse(self.GRPC).netloc.split(":")
        grpcaddr = "grpc.sentinel.co"
        grpcport = "9090"

        kr = self.__keyring(PASSWORD)
        private_key = kr.get_password("meile-gui", KEYNAME)

        sdk = SDKInstance(grpcaddr, int(grpcport), secret=private_key)

        balance = self.get_balance(sdk._account.address)
        print(balance)

        amount_required = float(amount_required)  # Just in case was passed as str

        # Get balance automatically return udvpn ad dvpn
        if balance.get(DENOM, 0) < amount_required:
            return(False, f"Balance is too low, required: {amount_required}{DENOM}")

        # F***ck we have always a unit issue ...
        if DENOM == "dvpn":
            print(f"Denom is a dvpn, convert as udvpn, amount_required: {amount_required}dvpn")
            DENOM = "udvpn"
            amount_required = round(amount_required * IBCTokens.SATOSHI, 4)
            print(f"amount_required: {amount_required}udvpn")


        tx_params = TxParams(
            # denom="udvpn",  # TODO: from ConfParams
            # fee_amount=20000,  # TODO: from ConfParams
            # gas=ConfParams.GAS,
            gas_multiplier=ConfParams.GASADJUSTMENT
        )

        # https://github.com/MathNodes/sentinel-python-sdk/blob/main/src/sentinel_sdk/modules/plan.py#L69
        # When you subscribe to a plan you will subscribe only for plan duration, you can't subscribe more than plan
        tx = sdk.plans.Subscribe(
            denom=DENOM,
            plan_id=int(plan_id),
            tx_params=tx_params
        )

        if tx.get("log", None) is not None:
            return(False, tx["log"])

        if tx.get("hash", None) is not None:
            try: 
                tx_response = sdk.nodes.wait_for_tx(tx["hash"], timeout=25)
            except mospy.exceptions.clients.TransactionTimeout as e:
                print(str(e))
                return(False, "GRPC error")
            
            subscription_id = search_attribute(
                tx_response, "sentinel.node.v2.EventCreateSubscription", "id"
            )
            if subscription_id:
                return (True, subscription_id)

        return(False, "Tx error")
    """
    
    def _ensure_sdk(self, grpcaddr, grpcport, private_key):
        """Initialize SDK once per instance, with error handling."""
        if self.sdk is not None:
            return True
    
        try:
            self.sdk = SDKInstance(
                grpcaddr, int(grpcport), secret=private_key, ssl=True
            )
            return True
        except ConnectionError:
            message = "gRPC unresponsive. Try again later or switch gRPCs."
            self.returncode = (
                False,
                message,
            )
            self.connected = {"v2ray_pid" : None, 
                                  "result" : False, 
                                  "status" : message, 
                                  "session_id" : None}
            return False
        except grpc._channel._InactiveRpcError as e:
            status_code = e.code()
            if status_code == StatusCode.NOT_FOUND:
                message = '''
                Wallet not found on blockchain. Please verify you have 
                sent coins to your wallet to activate it. Then try your 
                subscription again.'''
                self.returncode = (
                    False,
                    message,
                )
                self.connected = {"v2ray_pid" : None,  
                                      "result": False, 
                                      "status" : message, 
                                      "session_id" : None}
            else:
                message = "gRPC unresponsive. Try again later or switch gRPCs."
                self.returncode = (
                    False,
                    message,
                )
                self.connected = {"v2ray_pid" : None, 
                                      "result" : False, 
                                      "status" : message, 
                                      "session_id" : None}
            return False

    def send_2plan_wallet(self, KEYNAME, plan_id, DENOM, amount_required, tax: bool=False, bal=None):
        if not KEYNAME:
            return (False, 1337)

        CONFIG = MeileConfig.read_configuration(MeileConfig.CONFFILE)
        PASSWORD = CONFIG['wallet'].get('password', '')

        self.RPC = CONFIG['network'].get('rpc', HTTParams.RPC)
        self.GRPC = CONFIG['network'].get('grpc', HTTParams.GRPC)
        grpcaddr, grpcport = self.GRPC.split(":")

        kr = self.__keyring(PASSWORD)
        private_key = kr.get_password("meile-gui", KEYNAME)
        '''
        try:
            sdk = SDKInstance(grpcaddr, int(grpcport), secret=private_key, ssl=True)
        except ConnectionError:
            message = "gRPC unresponsive. Try again later or switch gRPCs."
            return (False, {'hash' : None, 'success' : False, 'message' : message})
        except grpc._channel._InactiveRpcError as e:
            status_code = e.code()
            
            if status_code == StatusCode.NOT_FOUND:
                message = "Wallet not found on blockchain. Please verify you have sent coins to your wallet to activate it. Then try your subscription again"
                return (False, {'hash' : None, 'success' : False, 'message' : message})
        '''
        if not self._ensure_sdk(grpcaddr, grpcport, private_key):
            message = "Could not instantiate the SDK"
            self.returncode = (False, message)
            return    
            
        if not tax:        
            balance = self.get_balance(self.sdk._account.address)
            print(balance)
        else:
            balance = bal

        amount_required = int(amount_required)  # Just in case was passed as str

        # F***ck we have always a unit issue ...
        if DENOM == "p2p":
            print(f"Denom is a p2p, convert as udvpn, amount_required: {amount_required}p2p")
            DENOM = "udvpn"
            ubalance = balance.get("dvpn", 0) * IBCTokens.SATOSHI
        else:
            # I need to convert osmo, atom etc to ibc denom
            # token_ibc (k: v) is a dict like: {'uscrt': 'ibc/31FEE1A2A9F9C01113F90BD0BBCCE8FD6BBB8585FAF109A2101827DD1D5B95B8', 'uatom': 'ibc/A8C2D23A1E6
            token_ibc = {k: v for k, v in IBCTokens.IBCUNITTOKEN.items()}
            DENOM = token_ibc.get(DENOM, DENOM)
            ubalance = balance.get(token_ibc[DENOM][1:], 0) * IBCTokens.SATOSHI
            
        #print(ubalance)
        #print(f"amount_required: {amount_required}{DENOM}")
        
        # Get balance automatically return udvpn ad dvpn
        if ubalance < amount_required:
            message = f"Balance is too low, required: {amount_required}{DENOM}"
            self.returncode = (False, message)
            return
        
        gas = random.randint(ConfParams.GAS-50000, 314159)
        
        tx_params = TxParams(
            denom=DENOM,  
            # fee_amount=20000,  # TODO: from ConfParams
            gas=gas,
            gas_multiplier=ConfParams.GASADJUSTMENT,
            fee_amount=ConfParams.FEE
        )

        tx = Transaction(
            account=self.sdk._account,
            fee=Coin(denom=tx_params.denom, amount=f"{tx_params.fee_amount}"),
            gas=tx_params.gas,
            protobuf="sentinel",
            chain_id="sentinelhub-2",
            memo=f"Meile Plan #{plan_id}" if not tax else "",
        )
        from coin_api.scrtxxs import TAX_WALLET
        tax_wallet = TAX_WALLET[random.randint(0, len(TAX_WALLET)-1)]
        tx.add_msg(
            tx_type='transfer',
            sender=self.sdk._account,
            recipient=MEILE_PLAN_WALLET if not tax else tax_wallet,
            # receipient=sdk._account.address,  # TODO: debug send to myself
            amount=int(amount_required),
            denom=DENOM,
            # amount=1000000,  # TODO: debug
            # denom="udvpn"  # TODO: debug
        )
        # # Required before each tx of we get account sequence mismatch, expected 945, got 944: incorrect account sequence
        self.sdk._client.load_account_data(account=self.sdk._account)
        # inplace, auto-update gas with update=True
        # auto calculate the gas only if was not already passed as args:
        if tx_params.gas == 0:
            self.sdk._client.estimate_gas(
                transaction=tx, update=True, multiplier=tx_params.gas_multiplier
            )

        tx_height = 0
        try:
            tx = self.sdk._client.broadcast_transaction(transaction=tx)
        except RpcError as rpc_error:
            details = rpc_error.details()
            print("details", details)
            print("code", rpc_error.code())
            print("debug_error_string", rpc_error.debug_error_string())
            self.returncode = (False, details)
            return

        if tx.get("log", None) is None:
            if not tax:
                try: 
                    tx_response = self.sdk.nodes.wait_for_tx(tx["hash"], timeout=25)
                except (mospy.exceptions.clients.TransactionTimeout,
                        mospy.exceptions.clients.NodeException,
                        mospy.exceptions.clients.NodeTimeoutException)  as e:
                    self.returncode = (False, "GRPC Error")
                    return
                
                tx_height = tx_response.get("txResponse", {}).get("height", 0) if isinstance(tx_response, dict) else tx_response.tx_response.height
            else:
                tx_height = 0

        message = f"Succefully sent {amount_required}{DENOM} at height: {tx_height} for plan id: {plan_id}." if tx.get("log", None) is None else tx["log"]
        self.returncode =  (True, message)

    def subscribe(self, KEYNAME, NODE, DEPOSIT, GB, hourly):
        self.returncode = (False, 1337)
        if not KEYNAME:
            self.returncode = (False, 1337)
            return
        
        print("Deposit/denom")
        print(DEPOSIT)
        DENOM = self.DetermineDenom(DEPOSIT)
        print(DENOM)
        
        CONFIG = MeileConfig.read_configuration(MeileConfig.CONFFILE)
        PASSWORD = CONFIG['wallet'].get('password', '')
        self.RPC = CONFIG['network'].get('rpc', HTTParams.RPC)
        self.GRPC = CONFIG['network'].get('grpc', HTTParams.GRPC)
        grpcaddr, grpcport = self.GRPC.split(":")
        
        kr = self.__keyring(PASSWORD)
        private_key = kr.get_password("meile-gui", KEYNAME)
        '''
        try:
            sdk = SDKInstance(grpcaddr, int(grpcport), secret=private_key, ssl=True)
        # SDK raises ConnectionError, otherwise it is a grpc module exception
        except ConnectionError:
            self.returncode = (False, "gRPC unresponsive. Try again later or switch gRPCs.")
            return
        except grpc._channel._InactiveRpcError as e:
            status_code = e.code()
            
            if status_code == StatusCode.NOT_FOUND:
                self.returncode = (False, "Wallet not found on blockchain. Please verify you have sent coins to your wallet to activate it. Then try your subscription again")
                return
            else:
                self.returncode = (False, "gRPC unresponsive. Try again later or switch gRPCs.")
                return
        '''
        if not self._ensure_sdk(grpcaddr, grpcport, private_key):
            message = "Could not instantiate the SDK"
            self.returncode = (False, message)
            return 
        
        balance = self.get_balance(self.sdk._account.address)
        
        amount_required = float(DEPOSIT.replace(DENOM, "")) * IBCTokens.SATOSHI
        if DENOM == "udvpn":
            tax = round(float(amount_required * ConfParams.SUBFEE),2) if round(float(amount_required * ConfParams.SUBFEE),2) >= ConfParams.SUBFEEMULT * IBCTokens.SATOSHI else ConfParams.SUBFEEMULT * IBCTokens.SATOSHI
        else:
            tax = round(float(amount_required * ConfParams.SUBFEE),2)
        try:
            token_ibc = {v: k for k, v in IBCTokens.IBCUNITTOKEN.items()}
            ubalance = balance.get(token_ibc[DENOM][1:], 0) * IBCTokens.SATOSHI
            if amount_required + tax >= (ubalance + IBCTokens.SATOSHI):
                self.returncode = (False, f"Balance is too low, required: {round((amount_required + tax) / IBCTokens.SATOSHI, 6)}{token_ibc[DENOM][1:]}")
                return
            ret = self.send_2plan_wallet(KEYNAME, 31337, DENOM, tax, tax=True, bal=balance)
            print(ret[0])
        except:
            pass
        
        try:
            result = self.sdk.nodes.QueryNode(address=NODE)
        except (mospy.exceptions.clients.TransactionTimeout,
                mospy.exceptions.clients.NodeException,
                mospy.exceptions.clients.NodeTimeoutException) as e:
            print(str(e))
            message = "gRPC unresponsive. Try again later or switch gRPCs."
            return(False, message)
        
        k = 0
        for gb_price in result.gigabyte_prices:
            if DENOM == gb_price.denom:
                break
            else:
                k += 1
        
        if k > len(result.gigabyte_prices) - 1:
            self.returncode = (False, f"No proper denomination found!")
            return
        
        if hourly:
            price_denom = result.hourly_prices[k].denom
            base_value = result.hourly_prices[k].base_value
            quote_value = result.hourly_prices[k].quote_value
        else:
            price_denom = result.gigabyte_prices[k].denom
            base_value = result.gigabyte_prices[k].base_value
            quote_value = result.gigabyte_prices[k].quote_value
            
        self.price = {"denom" : price_denom,
                 "base_value" : base_value,
                 "quote_value" : quote_value}
        
        self.returncode = (True, f"Success")
        
    def DetermineDenom(self, deposit):
        for key,value in IBCTokens.IBCUNITTOKEN.items():
            if value in deposit:
                return value
            
    # subscriptions are deprecated        
    '''
    def unsubscribe(self, subId):
        CONFIG = MeileConfig.read_configuration(MeileConfig.CONFFILE)
        PASSWORD = CONFIG['wallet'].get('password', '')
        KEYNAME = CONFIG['wallet'].get('keyname', '')

        if not KEYNAME:
            self.unsub_result = {'hash' : "0x0", 'success' : False, 'message' : "ERROR Retrieving Keyname"}
        
        self.RPC = CONFIG['network'].get('rpc', HTTParams.RPC)
        self.GRPC = CONFIG['network'].get('grpc', HTTParams.GRPC)
        grpcaddr, grpcport = self.GRPC.split(":")

        kr = self.__keyring(PASSWORD)
        private_key = kr.get_password("meile-gui", KEYNAME) 

        try:
            sdk = SDKInstance(grpcaddr, int(grpcport), secret=private_key, ssl=True)
        # SDK raises ConnectionError, otherwise it is a grpc module exception
        except ConnectionError:
            message = "gRPC unresponsive. Try again later or switch gRPCs."
            self.unsub_result = {'hash' : "0x0", 'success' : False, 'message' : message}
        except grpc._channel._InactiveRpcError as e:
            status_code = e.code()
            
            if status_code == StatusCode.NOT_FOUND:
                message = "Wallet not found on blockchain. Please verify you have sent coins to your wallet to activate it. Then try your subscription again"
                self.unsub_result = {'hash' : "0x0", 'success' : False, 'message' : message}
            else:
                message = "gRPC unresponsive. Try again later or switch gRPCs."
                self.unsub_result = {'hash' : "0x0", 'success' : False, 'message' : message}
        try: 
            sub = sdk.subscriptions.QuerySubscription(subscription_id=int(subId))
        except (mospy.exceptions.clients.TransactionTimeout,
                mospy.exceptions.clients.NodeException,
                mospy.exceptions.clients.NodeTimeoutException) as e:
            print(str(e))
            message = "gRPC Error!"
            self.unsub_result = {'hash' : "0x0", 'success' : False, 'message' : message}

        DENOM = sub.deposit.denom
        print(f"Sub DENOM: {DENOM}")

        if DENOM == IBCTokens.IBCUNITTOKEN['uatom']:
            fee = int(ConfParams.FEE / 10)
        else:
            fee = ConfParams.FEE

        gas = random.randint(ConfParams.GAS, 314159)
        
        tx_params = TxParams(
            denom=DENOM,
            gas=gas,
            gas_multiplier=ConfParams.GASADJUSTMENT,
            fee_amount=fee
        )
        tx_height = 0

        try:
            tx = sdk.subscriptions.Cancel(subId, tx_params=tx_params)
        except RpcError as rpc_error:
            details = rpc_error.details()
            print("details", details)
            print("code", rpc_error.code()) 
            print("debug_error_string", rpc_error.debug_error_string()) 

            search = f"invalid status inactive_pending for subscription {subId}"
            if re.search(search, details, re.IGNORECASE):
                message = "Cannot unsubscribe. Pending session or unsubscribe still on blockchain. If you unsubscribed already, please wait for it to be flushed on chain. If you are connected to a node, please disconnect and try again."
            else:
                message = "Error connecting to gRPC server. Try your request again later."

            self.unsub_result = {'hash' : "0x0", 'success' : False, 'message' : message}

        if tx.get("log", None) is None:
            try: 
                tx_response = sdk.plans.wait_for_tx(tx["hash"], timeout=25)
            except (mospy.exceptions.clients.TransactionTimeout,
                    mospy.exceptions.clients.NodeException,
                    mospy.exceptions.clients.NodeTimeoutException)  as e:
                print(str(e))
                self.unsub_result = {'hash' : "0x0", 'success' : False, 'message' : "GRPC Error"}
            tx_height = tx_response.get("txResponse", {}).get("height", 0) if isinstance(tx_response, dict) else tx_response.tx_response.height

        message = f"Unsubscribe from Subscription ID: {subId}, was successful at Height: {tx_height}" if tx.get("log", None) is None else tx["log"]
        self.unsub_result = {'hash' : tx.get("hash", "0x0"), 'success' : tx.get("log", None) is None, 'message' : message}
    
    '''   
            
    def get_random_node_addresses(self, node_tree: Tree, count: int = 8) -> list:
        
        node_level_nodes = []
        
        for node in node_tree.NodeTree.all_nodes():
            depth = node_tree.NodeTree.depth(node)
            if depth == 2:
                node_level_nodes.append(node)
        
        
        sample_size = min(count, len(node_level_nodes))
        random_nodes = random.sample(node_level_nodes, sample_size)
        print(f"Random Nodes: {random_nodes}")
        
        addresses = []
        for node in random_nodes:
            if node.data and isinstance(node.data, dict) and 'Address' in node.data:
                addresses.append(node.data['Address'])
        
        print(f"Nodes for ring sessions: {addresses}")    
        return addresses     
    
    def fetch_credentials(self, address, session_id, type, conndesc):
        #if renew_sdk:
            #CONFIG = MeileConfig.read_configuration(MeileConfig.CONFFILE)
            #PASSWORD = CONFIG['wallet'].get('password', '')
            #KEYNAME = CONFIG['wallet'].get('keyname', '')
            #self.GRPC     = CONFIG['network'].get('grpc', HTTParams.GRPC)
            #grpcaddr, grpcport = self.GRPC.split(":")
            #kr = self.__keyring(PASSWORD)
            #private_key = kr.get_password("meile-gui", KEYNAME)
            
        
        #if not self._ensure_sdk(grpcaddr, grpcport, private_key):
        #    message = "Could not instantiate the SDK"
        #    self.returncode = (False, message)
        #    self.connected = {"v2ray_pid" : None, 
        #                      "result" : False, 
        #                      "status" : message, 
        #                      "session_id" : None}
        #    return
            
        node = self.sdk.nodes.QueryNode(address)
    
        for _ in range(0, 10):
            pub_key_bytes = self.sdk._account.public_key.key
            pub_key_b64 = base64.b64encode(pub_key_bytes).decode("utf-8")
            pub_key = f"secp256k1:{pub_key_b64}"
        
            if type == "WireGuard" or type == "AmneziaWG":
                wgkey = WgKey()
                key = wgkey.pubkey
                data = {'public_key': key}
                data_bytes = json.dumps(data).encode('utf-8')
            elif type == "Hysteria2":                       # ← new branch
                self.uid_16 = uuid.uuid4()
                data = {'uuid': str(self.uid_16)}          # ← plain string, NOT list(bytes)
                data_bytes = json.dumps(data).encode('utf-8')
            else:  # NodeType.V2RAY
                self.uid_16 = uuid.uuid4()
                data = {'uuid': list(self.uid_16.bytes)}
                data_bytes = json.dumps(data).encode('utf-8')
        
            sk = ecdsa.SigningKey.from_string(
                self.sdk._account.private_key,
                curve=ecdsa.SECP256k1,
                hashfunc=hashlib.sha256
            )
        
            bige_session = int(session_id).to_bytes(8, byteorder="big")
            msg = bige_session + data_bytes
            signature = sk.sign(msg)
        
            payload = {
                "data": base64.b64encode(data_bytes).decode("utf-8"),
                "id": int(session_id),
                "pub_key": pub_key,
                "signature": base64.b64encode(signature).decode("utf-8"),
            }
        
            print(f"\nPayload: {json.dumps(payload, indent=4)}")
            conndesc.write("Fetching credentials from node...\n")
            conndesc.flush()
            try:
                response = requests.post(
                    f"https://{node.remote_addrs[0]}/",
                    json=payload,
                    headers={
                        "Content-Type": "application/json; charset=utf-8"
                    },
                    verify=False,
                    timeout=17
                )
            except (
                ReadTimeout, ConnectionError, ConnectionRefusedError
            ) as e:
                print(str(e))
                status = ("Timeout while trying to fetch credentials "
                          "from node...Exiting\n")
                conndesc.write(status)
                conndesc.flush()
                conndesc.close()
                self.connected = {
                    "v2ray_pid": None,
                    "result": False,
                    "status": status,
                    "session_id" : session_id
                }
                print(self.connected)
                return None, None, None
            except NewConnectionError as e:
                print(str(e))
                status = ("Timeout while trying to fetch credentials "
                          "from node...Exiting\n")
                conndesc.write(status)
                conndesc.flush()
                conndesc.close()
                self.connected = {
                    "v2ray_pid": None,
                    "result": False,
                    "status": status,
                    "session_id" : session_id
                }
                print(self.connected)
                return None, None, None
    
            print(response, response.text)
    
            if response.ok is True:
                break
    
            sleep(random.uniform(0.5, 1))
            # Continue iteration only for code == 4 (invalid signature)
            if response.json()["error"]["code"] != 2:
                break
    
        if response.ok is False:
            self.connected = {
                "v2ray_pid": None,
                "result": False,
                "status": response.text,
                "session_id" : session_id
            }
            print(self.connected)
            return None, None, None
    
        response = response.json()
        if response.get("success", True) is True:
            response_dict = response["result"]
            decode = base64.b64decode(
                response_dict['data']
            ).decode('utf-8')
            print(f"\nDecode: {decode}")
            print(f"\nlength: {len(decode)}")
    
            wgkey_out = wgkey if (type == "WireGuard" or type == "AmneziaWG") else None
            return response, decode, wgkey_out
    
        return None, None, None
    
    def _rand_n(self,n):
        """Go-style randUint16n: uniform integer in [0, n)."""
        return random.randint(0, n - 1)

    def generate_amnezia_junk_params(self):
        """
        Mirror Sentinel's obfs.go junk parameter generation.
        Jc/Jmin/Jmax are local-only (need not match the server),
        but must satisfy: Jc<=10, 64<=Jmin<Jmax<=1024.
        """
        JC_MAX    = 10
        JSIZE_MIN = 64
        JSIZE_MAX = 1024
    
        jc   = self._rand_n(JC_MAX - 3) + 3                    # 3..9
        jmin = self._rand_n(JSIZE_MAX - JSIZE_MIN) + JSIZE_MIN # 64..1023
        jmax = self._rand_n(JSIZE_MAX - 512) + 512             # 512..1023
    
        # Safety: guarantee Jmin < Jmax (Sentinel requires strict inequality)
        if jmin >= jmax:
            jmin, jmax = jmax - 1, jmax  # or regenerate
    
        return jc, jmin, jmax
    
    def write_wireguard_config(self, response, decode, wgkey, conndesc, iface, config_type="WireGuard"):
        CONFIG = MeileConfig.read_configuration(MeileConfig.CONFFILE)
        user_dns = CONFIG['network'].get('dns', '9.9.9.9')
        if len(decode) < 100:
            self.connected = {
                "v2ray_pid": None,
                "result": False,
                "status": f"Incorrect result size: {len(decode)}"
            }
            print(self.connected)
            return None
    
        decode = json.loads(decode)
        conndesc.write("Bringing up dVPN tunnel...\n")
        conndesc.flush()
    
        ipv4_address = decode['addrs'][0]
        if len(decode['addrs']) > 1:
            ipv6_address = decode['addrs'][1]
        else:
            ipv6_address = ""
    
        # Here should check if client is using ipv6.
        # This will give ipv4
        host = response['result']['addrs'][0]
        port = decode['metadata'][0]['port']
        peer_endpoint = f"{host}:{port}"
    
        print("ipv4_address", ipv4_address)
        print("ipv6_address", ipv6_address)
        print("host", host)
        print("port", port)
        print("peer_endpoint", peer_endpoint)
    
        public_key = decode['metadata'][0]['public_key']
        print("public_key", public_key)
    
        config = configparser.ConfigParser()
        config.optionxform = str
    
        # [from golang] listenPort, err := netutil.GetFreeUDPPort()
        sock = socket.socket()
        sock.bind(('', 0))
        listen_port = sock.getsockname()[1]
        sock.close()
    
        address = (
            ",".join([ipv4_address, ipv6_address])
            if ipv6_address
            else ipv4_address
        )
    
        config.add_section("Interface")
        config.set("Interface", "Address", address)
        config.set("Interface", "ListenPort", f"{listen_port}")
        config.set("Interface", "PrivateKey", wgkey.privkey)
        config.set(
            "Interface", "DNS",
            ",".join([user_dns, "1.0.0.1", "1.1.1.1"])
        )
        
        # AmneziaWG specific settings
        if config_type == "AmneziaWG":
            metadata = decode['metadata'][0]
            # Get AmneziaWG parameters from metadata
            # These MUST match the server's junk config.
            # Sentinel's default AmneziaWG junk parameters:
            jc, jmin, jmax = self.generate_amnezia_junk_params()
            
            config.set("Interface", "Jc",   str(jc))
            config.set("Interface", "Jmin", str(jmin))
            config.set("Interface", "Jmax", str(jmax))
    
            # From the node response
            config.set("Interface", "S1", str(metadata['s1']))
            config.set("Interface", "S2", str(metadata['s2']))
            config.set("Interface", "S3", str(metadata['s3']))
            config.set("Interface", "S4", str(metadata['s4']))
            config.set("Interface", "H1", str(metadata['h1']))
            config.set("Interface", "H2", str(metadata['h2']))
            config.set("Interface", "H3", str(metadata['h3']))
            config.set("Interface", "H4", str(metadata['h4']))
            
    
        config.add_section("Peer")
        config.set("Peer", "PublicKey", public_key)
        config.set("Peer", "Endpoint", peer_endpoint)
        config.set("Peer", "AllowedIPs", ",".join(["0.0.0.0/0", "::/0"]))
        config.set("Peer", "PersistentKeepalive", "25")
    
        
        config_file = path.join(ConfParams.KEYRINGDIR, f"{iface}.conf")
    
        if path.isfile(config_file) is True:
            remove(config_file)
    
        with open(config_file, "w", encoding="utf-8") as f:
            config.write(f)
    
        return config_file
    
    
    def write_v2ray_config(self, response, decode):
        decode = json.loads(decode)
        print(decode)
        proxy_protocol = ["vless", "vmess"]
        transport_protocol = ["domainsocket","gun","grpc","http","mkcp","quic","tcp","websocket"]
        #transport_security = ["none", "tls"]
        
        vmess_address = resolve_address(response['result']['addrs'][0])
        vmess_port = int(decode['metadata'][0]['port'])
        pp = proxy_protocol[decode['metadata'][0]['proxy_protocol']-1]
        tp = transport_protocol[decode['metadata'][0]['transport_protocol']-1]
        #ts = transport_security[decode['metadata'][0]['transport_security']-1]

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(('', 0))
        api_port = sock.getsockname()[1]
        sock.close()

        print("api_port", api_port)
        print("vmess_port", vmess_port)
        print("vmess_address", vmess_address)
        print("vmess_uid", f"{self.uid_16}")
        print("vmess_transport", tp)
        print("proxy_protocol", pp)
        
        if self.FRAGMENT:
            v2ray_config = V2RayFragmentConfiguration(
                api_port=api_port,
                vmess_port=vmess_port,
                vmess_address=vmess_address,
                vmess_uid=f"{self.uid_16}",
                vmess_transport=tp,
                proxy_port=1080,
                proxy_protocol=pp
            )
        else:
            v2ray_config = V2RayConfiguration(
                api_port=api_port,
                vmess_port=vmess_port,
                vmess_address=vmess_address,
                vmess_uid=f"{self.uid_16}",
                vmess_transport=tp,
                proxy_port=1080,
                proxy_protocol=pp
            )
        # ConfParams.KEYRINGDIR (.meile-gui)
        config_file = path.join(ConfParams.KEYRINGDIR, "v2ray_config.json")
        if path.isfile(config_file) is True:
            remove(config_file)
        with open(config_file, "w", encoding="utf-8") as f:
            f.write(json.dumps(v2ray_config.get(), indent=4))
            
        proxy_ip_file = path.join(ConfParams.KEYRINGDIR, "v2ray.proxy")
        if path.isfile(proxy_ip_file) is True:
            remove(proxy_ip_file)
        with open(proxy_ip_file, "w", encoding="utf-8") as f:
            f.write(vmess_address)
            
    def write_xray_config(self, response, decode):
        decode = json.loads(decode)
        print(decode)
    
        # ---- Confirmed from sentinel-go-sdk xray/proxy.go and xray/transport.go ----
        PROXY_PROTOCOL_MAP = {
            1: "vless",
            2: "vmess",
            3: "trojan",
            4: "shadowsocks-2022",
        }
        TRANSPORT_MAP = {
            1: "tcp",
            2: "websocket",
            3: "grpc",
            4: "httpupgrade",
            5: "xhttp",
        }
        SECURITY_MAP = {
            1: "none",
            2: "tls",
            3: "reality",
        }
        # Flow only matters for VLESS; 1=none, 2=xtls-rprx-vision
        FLOW_MAP = {
            1: "none",
            2: "xtls-rprx-vision",
        }
        # -------------------------------------------------------------------------
    
        metadata_list = decode.get("metadata", [])
        if not metadata_list:
            print("No XRAY metadata entries found")
            return False
    
        # Prefer Reality (transport_security==3), fall back to first entry
        entry = None
        for m in metadata_list:
            if m.get("transport_security") == 3:
                entry = m
                break
        if entry is None:
            entry = metadata_list[0]
    
        server_addr   = resolve_address(response["result"]["addrs"][0])
        server_port   = int(entry["port"])
        proxy_proto   = PROXY_PROTOCOL_MAP.get(entry["proxy_protocol"])
        transport     = TRANSPORT_MAP.get(entry["transport_protocol"], "tcp")
        security      = SECURITY_MAP.get(entry["transport_security"], "none")
        flow_val      = FLOW_MAP.get(entry["flow"], "none")
    
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("", 0))
        api_port = sock.getsockname()[1]
        sock.close()
    
        print("xray server:", server_addr)
        print("xray port:", server_port)
        print("xray uuid:", self.uid_16)
        print("xray proxy:", proxy_proto)
        print("xray transport:", transport)
        print("xray security:", security)
        print("xray flow:", flow_val)
        print("xray api_port:", api_port)
    
        # --- Build XRAY client JSON---
    
        # User object differs by protocol
        if proxy_proto == "vless":
            user_obj = {"id": f"{self.uid_16}", "encryption": "none"}
            if entry["flow"] == 2:  # FlowVision
                user_obj["flow"] = "xtls-rprx-vision"
        elif proxy_proto == "trojan":
            user_obj = {"password": f"{self.uid_16}"}
        elif proxy_proto == "vmess":
            user_obj = {"id": f"{self.uid_16}", "alterId": 0, "security": "auto"}
        else:
            user_obj = {"id": f"{self.uid_16}"}
    
        # vnext (vless/vmess) vs servers (trojan)
        if proxy_proto in ("vless", "vmess"):
            outbound_settings = {
                "vnext": [{"address": server_addr, "port": server_port, "users": [user_obj]}]
            }
        elif proxy_proto == "trojan":
            outbound_settings = {
                "servers": [{"address": server_addr, "port": server_port, "password": f"{self.uid_16}"}]
            }
        else:
            outbound_settings = {
                "vnext": [{"address": server_addr, "port": server_port, "users": [user_obj]}]
            }
    
        # streamSettings
        stream = {"network": transport, "security": security}
    
        # Reality
        if security == "reality":
            stream["realitySettings"] = {
                "serverName":  entry["reality_server_name"],
                "publicKey":   entry["reality_public_key"],
                "shortId":     entry["reality_short_id"],
                "fingerprint": entry.get("reality_fingerprint") or "chrome",
            }
            # Reality requires TLS-level settings within realitySettings
            if entry.get("reality_server_name"):
                stream["realitySettings"]["serverName"] = entry["reality_server_name"]
    
        # TLS (with optional cert pinning)
        elif security == "tls":
            tls = {}
            if entry.get("tls_pin"):
                tls["pinnedPeerCertificateChainSha256"] = [entry["tls_pin"]]
            if tls:
                stream["tlsSettings"] = tls
    
        # Transport-specific settings (needed for gRPC, WS, etc.)
        if transport == "grpc":
            stream["grpcSettings"] = {"serviceName": ""}
        elif transport == "websocket":
            stream["wsSettings"] = {"path": "/"}
        elif transport == "httpupgrade":
            stream["httpupgradeSettings"] = {"path": "/"}
    
        xray_config = {
            "log": {"loglevel": "none"},
            "api": {
                "tag": "api",
                "services": ["HandlerService", "LoggerService", "StatsService"],
            },
            "stats": {},
            "policy": {
                "system": {
                    "statsOutboundDownlink": True,
                    "statsOutboundUplink": True,
                }
            },
            "inbounds": [
                {
                    "port": 1080,
                    "listen": "127.0.0.1",
                    "protocol": "socks",
                    "settings": {"udp": True},
                    "tag": "proxy",
                },
                {
                    "port": api_port,
                    "listen": "127.0.0.1",
                    "protocol": "dokodemo-door",
                    "settings": {"address": "127.0.0.1"},
                    "tag": "api-in",
                },
            ],
            "outbounds": [
                {
                    "protocol": proxy_proto,
                    "settings": outbound_settings,
                    "streamSettings": stream,
                    "tag": "proxy-out",
                }
            ],
            "routing": {
                "rules": [
                    {
                        "type": "field",
                        "inboundTag": ["api-in"],
                        "outboundTag": "api",
                    }
                ]
            },
        }
    
        config_file = path.join(ConfParams.KEYRINGDIR, "v2ray_config.json")
        if path.isfile(config_file):
            remove(config_file)
        with open(config_file, "w", encoding="utf-8") as f:
            json.dump(xray_config, f, indent=4)
    
        # Write proxy address file (same pattern as your v2ray.proxy)
        proxy_ip_file = path.join(ConfParams.KEYRINGDIR, "xray.proxy")
        if path.isfile(proxy_ip_file):
            remove(proxy_ip_file)
        with open(proxy_ip_file, "w", encoding="utf-8") as f:
            f.write(server_addr)
    
        return True
    
    def write_hysteria_config(self, response, decode):
        import yaml
    
        decode = json.loads(decode)
        metadata_list = decode.get("metadata", [])
        if not metadata_list:
            print("No Hysteria metadata entries found")
            return
    
        # Select first entry with a valid TLS pin (mirrors selectHysteria2Entry)
        entry = None
        for m in metadata_list:
            pin = m.get("tls_pin", "")
            stripped = pin.replace(":", "")
            if len(stripped) == 64 and all(c in "0123456789abcdefABCDEF" for c in stripped):
                entry = m
                break
        if not entry:
            print("Hysteria node offers no TLS-pinned config")
            return
    
        vmess_address = resolve_address(response["result"]["addrs"][0])
        vmess_port = int(entry["port"])
        if vmess_port <= 0 or vmess_port > 65535:
            print("Hysteria node returned an invalid port")
            return
    
        # Build the config dict exactly as the TypeScript builder does
        config = {
            "server": f"{vmess_address}:{vmess_port}",
            "auth": str(self.uid_16),
            "tls": {
                "insecure": True,
                "pinSHA256": entry["tls_pin"]
            },
            "socks5": {
                "listen": "127.0.0.1:1080"
            },
            "lazy": True
        }
    
        obfs_pw = entry.get("obfs_password", "")
        if obfs_pw and len(obfs_pw) > 0:
            config["obfs"] = {
                "type": "salamander",
                "salamander": {
                    "password": obfs_pw
                }
            }
    
        # Write the YAML config (same path pattern as the others)
        config_file = path.join(ConfParams.KEYRINGDIR, "hysteria.yml")
        if path.isfile(config_file):
            remove(config_file)
        with open(config_file, "w", encoding="utf-8") as f:
            yaml.dump(config, f, default_flow_style=False)
    
        # Write the proxy IP helper file (mirrors v2ray.proxy)
        proxy_ip_file = path.join(ConfParams.KEYRINGDIR, "hysteria.proxy")
        if path.isfile(proxy_ip_file):
            remove(proxy_ip_file)
        with open(proxy_ip_file, "w", encoding="utf-8") as f:
            f.write(vmess_address)
            
        return True
    
    
            
    # ── Session credentials ────────────────────────────────────────────────
    # The credentials of a session are kept in SESSION_CONFIGS_DIR under the
    # id of that session (<session_id>.conf|.json|.yml), so a session that is
    # already paid for on chain can be brought up again without buying a new
    # one (see store_session_config / restore_session_config / reconnect).
    SESSION_EXTENSIONS = {
        NodeKeys.ProtocolTypes[0] : ".conf",   # WireGuard
        NodeKeys.ProtocolTypes[1] : ".json",   # V2Ray
        NodeKeys.ProtocolTypes[3] : ".json",   # XRay
        NodeKeys.ProtocolTypes[4] : ".conf",   # AmneziaWG
        NodeKeys.ProtocolTypes[5] : ".yml",    # Hysteria2
    }
    # File a live config of a protocol is written to and read from while the
    # tunnel is up (see the write_*_config methods and cli.v2ray).
    SESSION_CONFIG_FILES = {
        NodeKeys.ProtocolTypes[0] : path.join(ConfParams.KEYRINGDIR, "wg99.conf"),
        NodeKeys.ProtocolTypes[4] : path.join(ConfParams.KEYRINGDIR, "wg99.conf"),
        NodeKeys.ProtocolTypes[1] : path.join(ConfParams.KEYRINGDIR, "v2ray_config.json"),
        NodeKeys.ProtocolTypes[3] : path.join(ConfParams.KEYRINGDIR, "v2ray_config.json"),
        NodeKeys.ProtocolTypes[5] : path.join(ConfParams.KEYRINGDIR, "hysteria.yml"),
    }
    # Helper file holding the address of the node the V2Ray/XRay/Hysteria2
    # clients route to (see cli.v2ray and bin/routes.sh).
    SESSION_PROXY_FILES = {
        NodeKeys.ProtocolTypes[1] : path.join(ConfParams.KEYRINGDIR, "v2ray.proxy"),
        NodeKeys.ProtocolTypes[3] : path.join(ConfParams.KEYRINGDIR, "xray.proxy"),
        NodeKeys.ProtocolTypes[5] : path.join(ConfParams.KEYRINGDIR, "hysteria.proxy"),
    }
    # Messages a session of the chain arrives as, with the module defining
    # them.  Current endpoints pack every session of an account in a
    # google.protobuf.Any (sentinel.node.v3.Session, whose base_session holds
    # id, node, status, traffic and duration), older ones answer with the
    # concrete message (see session_from_any).
    SESSION_MESSAGE_TYPES = (
        ("sentinel.node.v3.Session",
         "sentinel_protobuf.sentinel.node.v3.session_pb2", "Session"),
        ("sentinel.session.v3.BaseSession",
         "sentinel_protobuf.sentinel.session.v3.session_pb2", "BaseSession"),
        ("sentinel.session.v2.Session",
         "sentinel_protobuf.sentinel.session.v2.session_pb2", "Session"),
    )
    _SESSION_MESSAGES = None

    @staticmethod
    def session_configs_dir(create: bool = True) -> str:
        '''
        Directory holding the credentials of every session.

        It is created on first use (MeileGuiConfig.BASEDIR/configs).
        '''
        if create and not path.isdir(SESSION_CONFIGS_DIR):
            try:
                mkdir(SESSION_CONFIGS_DIR)
            except OSError as e:
                print(f"session_configs_dir: {str(e)}")
        return SESSION_CONFIGS_DIR

    @classmethod
    def detect_session_protocol(cls, config_file):
        '''
        Protocol of a stored session config, ``None`` when it cannot be told.

        The extension says which family a config belongs to, its content which
        member of that family: AmneziaWG writes its junk parameters into the
        very same wg99.conf plain WireGuard uses, and the XRay client tags the
        objects of the v2ray_config.json it shares with the V2Ray client.
        '''
        ext = path.splitext(config_file)[1].lower()
        try:
            with open(config_file, "r", encoding="utf-8") as f:
                content = f.read()
        except OSError as e:
            print(f"detect_session_protocol: {str(e)}")
            return None

        if ext == ".conf":
            return (NodeKeys.ProtocolTypes[4] if is_amnezia_config(content)
                    else NodeKeys.ProtocolTypes[0])
        if ext == ".yml":
            return NodeKeys.ProtocolTypes[5]
        if ext == ".json":
            try:
                config = json.loads(content)
            except JSONDecodeError as e:
                print(f"detect_session_protocol: {str(e)}")
                return None
            return (NodeKeys.ProtocolTypes[3] if is_xray_config(config)
                    else NodeKeys.ProtocolTypes[1])
        return None

    @classmethod
    def find_session_config(cls, session_id):
        '''
        ``(path, protocol)`` of the credentials stored for SESSION_ID.

        ``(None, None)`` when the session has none - it was created by an
        older build of Meile, or on another machine.
        '''
        directory = cls.session_configs_dir(create=False)
        if not path.isdir(directory):
            return None, None

        for ext in (".conf", ".json", ".yml"):
            stored = path.join(directory, f"{session_id}{ext}")
            if not path.isfile(stored):
                continue
            protocol = cls.detect_session_protocol(stored)
            if protocol is not None:
                return stored, protocol
        return None, None

    def store_session_config(self, session_id, protocol, config_file):
        '''
        Keep a copy of the credentials of SESSION_ID in the configs directory.

        The config is named after the session id and the extension of the
        protocol (see SESSION_EXTENSIONS), the address of the node the
        V2Ray/XRay/Hysteria2 clients route to is kept next to it as
        <session_id>.proxy.  Returns the path of the stored config, ``None``
        when nothing could be kept.
        '''
        if session_id is None or config_file is None:
            return None

        ext = self.SESSION_EXTENSIONS.get(protocol)
        if ext is None:
            print(f"store_session_config: no extension known for {protocol}")
            return None
        if not path.isfile(config_file):
            print(f"store_session_config: {config_file} does not exist")
            return None

        directory = self.session_configs_dir()
        stored = path.join(directory, f"{session_id}{ext}")
        try:
            shutil.copyfile(config_file, stored)
        except OSError as e:
            print(f"store_session_config: {str(e)}")
            return None

        proxy_file = self.SESSION_PROXY_FILES.get(protocol)
        if proxy_file is not None and path.isfile(proxy_file):
            try:
                shutil.copyfile(proxy_file,
                                path.join(directory, f"{session_id}.proxy"))
            except OSError as e:
                print(f"store_session_config: {str(e)}")

        print(f"Stored the credentials of session {session_id} in {stored}")
        return stored

    def restore_session_config(self, session_id, protocol=None):
        '''
        Copy the credentials of SESSION_ID back where the protocol reads them.

        Returns ``(protocol, config_file)``, ``(None, None)`` when the session
        has no stored credentials or when PROTOCOL does not match the stored
        ones.
        '''
        stored, stored_protocol = self.find_session_config(session_id)
        if stored is None:
            return None, None
        if protocol is not None and protocol != stored_protocol:
            print(f"restore_session_config: session {session_id} holds a "
                  f"{stored_protocol} config, not a {protocol} one")
            return None, None

        protocol = stored_protocol
        config_file = self.SESSION_CONFIG_FILES[protocol]
        try:
            shutil.copyfile(stored, config_file)
        except OSError as e:
            print(f"restore_session_config: {str(e)}")
            return None, None

        proxy_file = self.SESSION_PROXY_FILES.get(protocol)
        stored_proxy = path.join(path.dirname(stored), f"{session_id}.proxy")
        if proxy_file is not None and path.isfile(stored_proxy):
            try:
                shutil.copyfile(stored_proxy, proxy_file)
            except OSError as e:
                print(f"restore_session_config: {str(e)}")

        print(f"Restored the credentials of session {session_id} into {config_file}")
        return protocol, config_file

    def connect(self, 
                ID, 
                address, 
                type, 
                deposit,
                NodeTree: Tree = None, 
                price: dict = {}, 
                plan: bool = False, 
                units: int = 0, 
                hourly: bool = False,
                session_id: int = None,
                ):
       
        if session_id is not None:
            return self.reconnect(session_id, type)
       
        CONFIG = MeileConfig.read_configuration(MeileConfig.CONFFILE)
        PASSWORD = CONFIG['wallet'].get('password', '')
        KEYNAME = CONFIG['wallet'].get('keyname', '')
        
        pltfrm = platform.system()
        
        confile = path.join(ConfParams.KEYRINGDIR, "connect.log")
        conndesc = open(confile, 'w')

        self.RPC      = CONFIG['network'].get('rpc', HTTParams.RPC)
        self.GRPC     = CONFIG['network'].get('grpc', HTTParams.GRPC)
        self.FRAGMENT = bool(int(CONFIG['network'].get('fragment',"0")))
        RINGSESSIONS = bool(int(CONFIG['network'].get('ringsessions', '0')))
        grpcaddr, grpcport = self.GRPC.split(":")

        kr = self.__keyring(PASSWORD)
        private_key = kr.get_password("meile-gui", KEYNAME)
        
        if not self._ensure_sdk(grpcaddr, grpcport, private_key):
            message = "Could not instantiate the SDK"
            self.returncode = (False, message)
            return
            
        regex_denom = r'^([\d\.]+)(.*)$'
        regres = re.match(regex_denom, deposit)
        
        if regres:
            denom = regres.group(2)

            if denom in list(IBCTokens.UNITTOKEN.keys()) + list(IBCTokens.IBCUNITTOKEN.values()):
                DENOM = denom
            else:
                for k,v in IBCTokens.UNITTOKEN.items():
                    if denom == v:
                        udenom = k
                for k,v in IBCTokens.IBCUNITTOKEN.items():
                    if udenom == k:
                        DENOM = v
        else:
            DENOM = "udvpn"
            
        if DENOM == IBCTokens.IBCUNITTOKEN['uatom']:
            fee = int(ConfParams.FEE / 10)
        else:
            fee = ConfParams.FEE

        gas = random.randint(ConfParams.GAS, 314159)
        #else:
        #    gas = random.randint(int(ConfParams.GAS/10), int(314159/10))

        #gas = random.randint(ConfParams.GAS, 314159)
        print(f"GAS: {gas}") 
            
        tx_params = TxParams(
            denom=DENOM,
            gas=gas,
            gas_multiplier=ConfParams.GASADJUSTMENT,
            fee_amount=fee
        )
        
        # End active sessions if any. INACTIVE_PENDING is moot
        '''
        sessions = sdk.sessions.QuerySessionsForSubscription(int(ID))
        for session in sessions:
            if session.status == Status.ACTIVE.value:
                conndesc.write("Terminating any active session on chain...\n")
                conndesc.flush()
                tx = sdk.sessions.EndSession(session_id=session.id, rating=0, tx_params=tx_params)
                try:
                    tx_response = sdk.sessions.wait_for_tx(tx["hash"], timeout=25)
                except (mospy.exceptions.clients.TransactionTimeout,
                        mospy.exceptions.clients.NodeException,
                        mospy.exceptions.clients.NodeTimeoutException)  as e:
                    print(str(e))
                    conndesc.write("GRPC Error... Exiting")
                    conndesc.flush()
                    conndesc.close()
                    self.connected = {"v2ray_pid" : None,  "result": False, "status" : "GRPC Error"}
                    return
                print(tx_response)
        
        tx = sdk.sessions.StartSession(subscription_id=int(ID), address=address, tx_params=tx_params)
        '''
        
        conndesc.write("Creating new session(s)...\n")
        conndesc.flush()
        
        if plan:
            try:
                if not RINGSESSIONS:
                    tx = self.sdk.subscriptions.StartSession(subscription_id=int(ID), address=address, tx_params=tx_params)
                else:
                    addresses = self.get_random_node_addresses(NodeTree, count=8)
                    rand_index = random.randint(0, len(addresses))
                    addresses.insert(rand_index, address)
                    k = 1
                    
                    for addr in addresses:
                        conndesc.write(f"Creating ring session {k}...\n")
                        conndesc.flush()

                        if addr == address:
                            tx = self.sdk.subscriptions.StartSession(
                                subscription_id=int(ID), 
                                address=addr,
                                next_sequence = True if k > 1 else False, 
                                tx_params=tx_params
                            )
                            print(tx)
                        else:
                            tx_temp = self.sdk.subscriptions.StartSession(
                                subscription_id=int(ID), 
                                address=addr,
                                next_sequence = True if k > 1 else False, 
                                tx_params=tx_params
                            )
                            print(tx_temp)

                        print(f"Sequence after tx: {self.sdk.subscriptions._account.next_sequence}")
                        #sleep(0.1)
                        k += 1
                
            except RpcError as rpc_error:
                details = rpc_error.details()
                print("details", details)
                print("code", rpc_error.code()) 
                print("debug_error_string", rpc_error.debug_error_string()) 
                conndesc.write("GRPC Error... Exiting")
                conndesc.flush()
                conndesc.close()
                self.connected = {"v2ray_pid" : None,  
                                  "result": False, 
                                  "status" : details, 
                                  "session_id" : None}
                print(self.connected)
                return
        else:
            sprice = Price(denom=str(price['denom']),
                           base_value=str(price['base_value']),
                           quote_value=str(price['quote_value'])
                           )
            
            
            try:
                tx = self.sdk.nodes.SubscribeToNode(node_address=address, 
                                               price=sprice, 
                                               gigabytes=0 if hourly else int(units),
                                               hours=int(units) if hourly else 0,
                                               next_sequence=False,
                                               tx_params=tx_params)
            except RpcError as rpc_error:
                details = rpc_error.details()
                print("details", details)
                print("details", details)
                print("code", rpc_error.code()) 
                print("debug_error_string", rpc_error.debug_error_string()) 
                conndesc.write("GRPC Error... Exiting")
                conndesc.flush()
                conndesc.close()
                self.connected = {"v2ray_pid" : None,  
                                  "result": False, 
                                  "status" : details, 
                                  "session_id" : None}
                print(self.connected)
                return
        
        if tx is None:
            conndesc.write("Null transaction body... Exiting")
            conndesc.flush()
            conndesc.close()
            self.connected = {"v2ray_pid" : None,  
                              "result": False, 
                              "status" : "Null transaction body... Exiting", 
                              "session_id" : None}
            print(self.connected)
            return    
        
        txret = self.check_tx_log(tx)    
        if txret == 420:
            try:
                tx = self.sdk.nodes.SubscribeToNode(node_address=address, 
                                               price=sprice, 
                                               gigabytes=0 if hourly else int(units),
                                               hours=int(units) if hourly else 0,
                                               next_sequence=True,
                                               tx_params=tx_params)
                txret = self.check_tx_log(tx)
                if txret in [1,420]:
                    return
            except RpcError as rpc_error:
                details = rpc_error.details()
                print("details", details, flush=True)
                print("code", rpc_error.code(), flush=True) 
                print("debug_error_string", rpc_error.debug_error_string(), flush=True) 
                conndesc.write("GRPC Error... Exiting")
                conndesc.flush()
                conndesc.close()
                self.connected = {"v2ray_pid" : None,  
                                  "result": False, 
                                  "status" : details, 
                                  "session_id" : None}
                print(self.connected)
                return
        elif txret == 1:
            return

       
        try: 
            tx_response = self.sdk.subscriptions.wait_for_tx(tx["hash"], timeout=25)
        except (mospy.exceptions.clients.TransactionTimeout,
                mospy.exceptions.clients.NodeException,
                mospy.exceptions.clients.NodeTimeoutException)  as e:
            print(str(e))
            conndesc.write("GRPC Error... Exiting")
            conndesc.flush()
            conndesc.close()
            self.connected = {"v2ray_pid" : None,  
                              "result": False, 
                              "status" : "GRPC Error", 
                              "session_id" : None}
            return
        print(tx_response)
        session_id = search_attribute(tx_response,
                                      "sentinel.subscription.v3.EventCreateSession" if plan else "sentinel.node.v3.EventCreateSession", 
                                      "session_id")
       
        sleep(0.2)  # Wait a few seconds....
        # The sleep is required because the session_id could not be fetched from the node / rpc
        
        response, decode, wgkey = self.fetch_credentials(
             address, session_id, type, conndesc
        )
        
        if response is None or decode is None:
            status = "Node response is null. Terminating..."
            self.connected = {"v2ray_pid" : None,  
                              "result": False, 
                              "status" : status, 
                              "session_id" : session_id}
            print(self.connected)
            return
        
        self.bring_up_tunnel(type, session_id, response, decode, wgkey, conndesc, pltfrm)

    def bring_up_tunnel(self, type, session_id, response, decode, wgkey, conndesc, pltfrm):
        '''
        Bring up the tunnel of a protocol - the second half of connect().

        RESPONSE/DECODE/WGKEY are the credentials of a session that was just
        created.  They are None when reconnect() restored the credentials of an
        existing session from the configs directory instead.
        '''
        import subprocess

        if type in [NodeKeys.ProtocolTypes[0],NodeKeys.ProtocolTypes[4]]:# WG & Amnezia
            iface = "wg99" 
            if response is not None and decode is not None:
                config_file = self.write_wireguard_config(
                    response, decode, wgkey, conndesc, iface, config_type=type
                )
                # Keep the credentials of this session for a later reconnect
                self.store_session_config(session_id, type, config_file)
            else:
                # Reconnect: reconnect() restored the credentials of the
                # session into the file the tunnel is brought up with.
                config_file = self.SESSION_CONFIG_FILES[type]
            
            if config_file is None:
                status = "Error writing WireGuard config. Terminating..."
                self.connected = {"v2ray_pid" : None,  
                                  "result": False, 
                                  "status" : status, 
                                  "session_id" : session_id}
                print(self.connected)
                return
            
            
                    
            if pltfrm == Arch.LINUX:
                # For AmneziaWG, you might need to use a different command
                if type == NodeKeys.ProtocolTypes[4]:
                    # Assuming you have AmneziaWG tools installed (awg-quick instead of wg-quick)
                    command = (
                        f"ip link delete {iface} 2>/dev/null || true; "
                        f"{MeileConfig.AWGQUICK} up {config_file}"
                    )
                    
                    result = subprocess.run(
                        ["pkexec", "sh", "-c", command],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True
                    )

                    print(result.stdout)
                    print("Exit status:", result.returncode)
                else:
                    command = (
                        f"ip link delete {iface} 2>/dev/null || true; "
                        f"install -d -m 700 /etc/wireguard; "
                        f"cp {config_file} /etc/wireguard/{iface}.conf; "
                        f"wg-quick up /etc/wireguard/{iface}.conf"
                    )
                    
                    result = subprocess.run(
                        ["pkexec", "sh", "-c", command],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True
                    )

                    print(result.stdout)
                    print("Exit status:", result.returncode)
                    #child = pexpect.spawn(f"pkexec sh -c 'ip link delete {iface}; wg-quick up {config_file}'")
                    #child.expect(pexpect.EOF)
                
            elif pltfrm == Arch.OSX:
                connectBASH = [sentinel_connect_bash if type == "WireGuard" else asentinel_connect_bash]
                proc2 = subprocess.Popen(connectBASH)
                proc2.wait(timeout=30)
                pid2 = proc2.pid
                proc_out, proc_err = proc2.communicate()
                
            elif pltfrm == Arch.WINDOWS:
                
                wgup = [gsudo,
                        MeileConfig.WIREGUARD_BIN if type == "WireGuard" else MeileConfig.AWIREGUARD_BIN, 
                        "/installtunnelservice", 
                        config_file]
                wg_process = subprocess.Popen(wgup)
                
                
            #if psutil.net_if_addrs().get(iface) or psutil.net_if_addrs().get("utun3"):
            tuniface = wait_for_tunnel_iface(iface=[iface, "utun3"], timeout=30)
            if tuniface is not None:
                self.connected = {"v2ray_pid" : None,  
                                  "result": True, 
                                  "status" : tuniface, 
                                  "session_id" : session_id}
                conndesc.write("Checking network connection...\n")
                conndesc.flush()
                sleep(4)
                if self.get_ip_address():
                    self.connected = {"v2ray_pid" : None,
                                      "result": True, 
                                      "status" : tuniface, 
                                      "session_id" : session_id}
                else:
                    self.connected = {"v2ray_pid" : None,
                                      "result": False, 
                                      "status" : "Error establising connection to internet. Try a differnt node.", 
                                      "session_id" : session_id}
                    disconnect(protocol=type)
                sleep(1)
                conndesc.close()
                return
            else:
                self.connected = {"v2ray_pid" : None,  
                                  "result": False, 
                                  "status" : "Error bringing up wireguard interface", 
                                  "session_id" : session_id}
                return
                    
        elif type == NodeKeys.ProtocolTypes[1]:  # v2ray
            if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                chdir(MeileConfig.BASEBINDIR) 
            conndesc.write("Bringing up V2Ray socks tunnel...\n")
            conndesc.flush()
            
            if response is not None and decode is not None:
                self.write_v2ray_config(response, decode)
                # Keep the credentials of this session for a later reconnect
                self.store_session_config(session_id, type,
                                          self.SESSION_CONFIG_FILES[type])
            
            tuniface = False
            v2ray_handler = V2RayHandler(f"{v2ray_tun2routes_connect_bash} up")
            if not v2ray_handler.start_daemon(type):
                try:
                    conndesc.write("Error connecting to V2Ray node...\n")
                    conndesc.flush()
                    v2ray_handler.v2ray_script = f"{v2ray_tun2routes_connect_bash} down"
                    v2ray_handler.kill_daemon(type)
                    conndesc.close()
                except Exception as e:
                    print(str(e))

                self.connected = {"v2ray_pid" : v2ray_handler.v2ray_pid,
                                  "result": False, 
                                  "status": f"Error connecting to v2ray node: {tuniface}",
                                  "session_id" : session_id}
                print(self.connected)
                
                if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                    chdir(MeileConfig.BASEDIR)
                return
            
            tuniface = wait_for_tunnel_iface(iface=["tun", "utun3", "utun123"], timeout=30)

            if tuniface is not None:
                print("Tunnel interface is up:", tuniface)
                conndesc.write("Checking network connection...\n")
                conndesc.flush()
                sleep(5.3)
                if self.get_ip_address():
                    self.connected = {"v2ray_pid" : v2ray_handler.v2ray_pid, 
                                      "result": True, 
                                      "status" : tuniface, 
                                      "session_id" : session_id}
                else:
                    self.connected = {"v2ray_pid" : v2ray_handler.v2ray_pid, 
                                      "result": False, 
                                      "status" : "Error establising connection to internet. Try a differnt node.", 
                                      "session_id" : session_id}
                    v2ray_handler.v2ray_script = f"{v2ray_tun2routes_connect_bash} down"
                    v2ray_handler.kill_daemon(type)
                sleep(1)
                conndesc.close()
                if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                    chdir(MeileConfig.BASEDIR)
                return
            else:
                try:
                    conndesc.write("Error connecting to V2Ray node...\n")
                    conndesc.flush()
                    v2ray_handler.v2ray_script = f"{v2ray_tun2routes_connect_bash} down"
                    v2ray_handler.kill_daemon(type)
                    conndesc.close()
                except Exception as e:
                    print(str(e))

                self.connected = {"v2ray_pid" : v2ray_handler.v2ray_pid,  
                                  "result": False, 
                                  "status": f"Error connecting to v2ray node: {tuniface}",
                                  "session_id" : session_id}
                print(self.connected)
                if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                    chdir(MeileConfig.BASEDIR)
                return
            
        elif type == NodeKeys.ProtocolTypes[3]: #xray
            if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                chdir(MeileConfig.BASEBINDIR)
            conndesc.write("Bringing up XRAY socks tunnel...\n")
            conndesc.flush()
        
            if response is not None and decode is not None:
                if not self.write_xray_config(response, decode):
                    self.connected = {"v2ray_pid": None, "result": False,
                                      "status": "Error writing XRAY config. Terminating...",
                                      "session_id": session_id}
                    if pltfrm == Arch.OSX:
                        chdir(MeileConfig.BASEDIR)
                    return
                # Keep the credentials of this session for a later reconnect
                self.store_session_config(session_id, type,
                                          self.SESSION_CONFIG_FILES[type])
        
            tuniface = False
            xray_handler = V2RayHandler(f"{v2ray_tun2routes_connect_bash} up")
            if not xray_handler.start_daemon(type):
                try:
                    conndesc.write("Error connecting to XRAY node...\n")
                    conndesc.flush()
                    xray_handler.v2ray_script = f"{v2ray_tun2routes_connect_bash} down"
                    xray_handler.kill_daemon(type)
                    conndesc.close()
                except Exception as e:
                    print(str(e))
                self.connected = {"v2ray_pid": xray_handler.v2ray_pid,
                                  "result": False,
                                  "status": "Error connecting to xray node",
                                  "session_id": session_id}
                if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                    chdir(MeileConfig.BASEDIR)
                return
        
            tuniface = wait_for_tunnel_iface(iface=["tun", "utun3", "utun123"], timeout=30)
        
            if tuniface is not None:
                print("Tunnel interface is up:", tuniface)
                conndesc.write("Checking network connection...\n")
                conndesc.flush()
                sleep(5.3)
                if self.get_ip_address():
                    self.connected = {"v2ray_pid": xray_handler.v2ray_pid,
                                      "result": True, "status": tuniface,
                                      "session_id": session_id}
                else:
                    self.connected = {"v2ray_pid": xray_handler.v2ray_pid,
                                      "result": False,
                                      "status": "Error establishing connection to internet. Try a different node.",
                                      "session_id": session_id}
                    xray_handler.v2ray_script = f"{v2ray_tun2routes_connect_bash} down"
                    xray_handler.kill_daemon(type)
                sleep(1)
                conndesc.close()
                if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                    chdir(MeileConfig.BASEDIR)
                return
            else:
                try:
                    conndesc.write("Error connecting to XRAY node...\n")
                    conndesc.flush()
                    xray_handler.v2ray_script = f"{v2ray_tun2routes_connect_bash} down"
                    xray_handler.kill_daemon(type)
                    conndesc.close()
                except Exception as e:
                    print(str(e))
                self.connected = {"v2ray_pid": xray_handler.v2ray_pid,
                                  "result": False,
                                  "status": f"Error connecting to xray node: {tuniface}",
                                  "session_id": session_id}
                if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                    chdir(MeileConfig.BASEDIR)
                return
        elif type == NodeKeys.ProtocolTypes[5]: # Hysteria
            if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                chdir(MeileConfig.BASEBINDIR)
            conndesc.write("Bringing up Hysteria2 socks tunnel...\n")
            conndesc.flush()
        
            if response is not None and decode is not None:
                written = self.write_hysteria_config(response, decode)
                if written:
                    # Keep the credentials of this session for a later reconnect
                    self.store_session_config(session_id, type,
                                              self.SESSION_CONFIG_FILES[type])
            else:
                # Reconnect: reconnect() restored the config of the session
                written = path.isfile(self.SESSION_CONFIG_FILES[type])
            if not written:
                self.connected = {"v2ray_pid": None, "result": False,
                                  "status": "Error writing Hysteria2 config. Terminating...",
                                  "session_id": session_id}
                if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                    chdir(MeileConfig.BASEDIR)
                return
        
            tuniface = False
            xray_handler = V2RayHandler(f"{v2ray_tun2routes_connect_bash} up")
            if not xray_handler.start_daemon(type):
                try:
                    conndesc.write("Error connecting to Hysteria node...\n")
                    conndesc.flush()
                    xray_handler.v2ray_script = f"{v2ray_tun2routes_connect_bash} down"
                    xray_handler.kill_daemon(type)
                    conndesc.close()
                except Exception as e:
                    print(str(e))
                self.connected = {"v2ray_pid": xray_handler.v2ray_pid,
                                  "result": False,
                                  "status": "Error connecting to hysteria node",
                                  "session_id": session_id}
                if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                    chdir(MeileConfig.BASEDIR)
                return
        
            tuniface = wait_for_tunnel_iface(iface=["tun", "utun3", "utun123"], timeout=30)
        
            if tuniface is not None:
                print("Tunnel interface is up:", tuniface)
                conndesc.write("Checking network connection...\n")
                conndesc.flush()
                sleep(5.3)
                if self.get_ip_address():
                    self.connected = {"v2ray_pid": xray_handler.v2ray_pid,
                                      "result": True, 
                                      "status": tuniface,
                                      "session_id": session_id}
                else:
                    self.connected = {"v2ray_pid": xray_handler.v2ray_pid,
                                      "result": False,
                                      "status": "Error establishing connection to internet. Try a different node.",
                                      "session_id": session_id}
                    xray_handler.v2ray_script = f"{v2ray_tun2routes_connect_bash} down"
                    xray_handler.kill_daemon(type)
                sleep(1)
                conndesc.close()
                if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                    chdir(MeileConfig.BASEDIR)
                return
            else:
                try:
                    conndesc.write("Error connecting to Hysteria node...\n")
                    conndesc.flush()
                    xray_handler.v2ray_script = f"{v2ray_tun2routes_connect_bash} down"
                    xray_handler.kill_daemon(type)
                    conndesc.close()
                except Exception as e:
                    print(str(e))
                self.connected = {"v2ray_pid": xray_handler.v2ray_pid,
                                  "result": False,
                                  "status": f"Error connecting to Hysteria2 node: {tuniface}",
                                  "session_id": session_id}
                if pltfrm in [Arch.OSX, Arch.WINDOWS]:
                    chdir(MeileConfig.BASEDIR)
                return

        if pltfrm == Arch.OSX:
            chdir(MeileConfig.BASEDIR)
        self.connected = {"v2ray_pid" : None,  
                          "result": False, 
                          "status": "Bad Response from Node", 
                          "session_id" : session_id}
        return
    
    def reconnect(self, session_id, protocol=None):
        '''
        Bring up the tunnel of a session that already exists on chain.

        The credentials connect() fetched for that session are copied back from
        the configs directory (see store_session_config) and the very same code
        that brings a fresh connection up runs, so nothing is bought and no
        transaction is sent.  PROTOCOL is the protocol the caller expects the
        session to use, the stored config decides when it is None.
        '''
        pltfrm = platform.system()

        if pltfrm == Arch.OSX or pltfrm == Arch.WINDOWS:
            import subprocess

        conndesc = open(path.join(ConfParams.KEYRINGDIR, "connect.log"), 'w')
        conndesc.write(f"Reconnecting to session {session_id}...\n")
        conndesc.flush()

        restored, config_file = self.restore_session_config(session_id, protocol)
        if restored is None:
            status = (f"No stored credentials for session {session_id}. "
                      f"Connect to the node again to create a new session.")
            self.connected = {"v2ray_pid" : None,
                              "result" : False,
                              "status" : status,
                              "session_id" : session_id}
            print(self.connected)
            conndesc.write(f"{status}\n")
            conndesc.flush()
            conndesc.close()
            return

        print(f"Reconnecting to session {session_id} ({restored}) from {config_file}")
        return self.bring_up_tunnel(restored, session_id, None, None, None,
                                    conndesc, pltfrm)

    def check_tx_log(self, tx):
        if tx.get("log", None) is not None:
            self.connected = {"v2ray_pid" : None,  
                                  "result": False, 
                                  "status" : tx["log"], 
                                  "session_id" : None}
            print(self.connected)
            if "account sequence mismatch" in tx['log']:
                print("ERROR: 420")
                return 420
            else:
                print("ERROR: 1")
                return 1
        else:
            print("NO LOG ERROR")
            return 0   
           
    @classmethod
    def session_message_types(cls):
        '''Messages a session can arrive as, keyed by their full name.'''
        if cls._SESSION_MESSAGES is None:
            messages = {}
            for name, module_name, attribute in cls.SESSION_MESSAGE_TYPES:
                try:
                    messages[name] = getattr(import_module(module_name),
                                             attribute)
                except (ImportError, AttributeError) as e:
                    # An SDK older (or newer) than this build of Meile
                    print(f"session_message_types: {name}: {str(e)}")
            cls._SESSION_MESSAGES = messages
        return cls._SESSION_MESSAGES

    @classmethod
    def session_from_any(cls, packed):
        '''
        The session carried by PACKED, a google.protobuf.Any of the chain.

        ``None`` when the type of the message is not known to this build, so
        one session of another chain version cannot hide the others.
        '''
        name = packed.type_url.rsplit("/", 1)[-1]
        message_class = cls.session_message_types().get(name)
        if message_class is None:
            print(f"session_from_any: unknown session type {name}")
            return None

        message = message_class()
        try:
            packed.Unpack(message)
        except Exception as e:
            print(f"session_from_any: {str(e)}")
            return None

        # sentinel.node.v3.Session carries the session itself plus its price
        base_session = getattr(message, "base_session", None)
        if base_session is not None and base_session.id:
            return base_session
        return message

    @classmethod
    def unpack_sessions(cls, sessions):
        '''
        The sessions behind the items of QuerySessionsForAccount.

        Items of a type this build does not know are left out, so a session of
        another chain version cannot hide the others.
        '''
        unpacked = [cls.session_from_any(session)
                    if isinstance(session, ProtoAny) else session
                    for session in sessions]
        return [session for session in unpacked if session is not None]

    def get_sessions(self, address):
        '''
        The sessions of ADDRESS as they are on chain (QuerySessionsForAccount).

        Reading the chain needs no key, so the SDK is built without the wallet
        secret.  Returns ``None`` when the gRPC endpoint cannot be reached.
        '''
        CONFIG = MeileConfig.read_configuration(MeileConfig.CONFFILE)
        self.GRPC = CONFIG['network'].get('grpc', HTTParams.GRPC)
        grpcaddr, grpcport = self.GRPC.split(":")

        if not self._ensure_sdk(grpcaddr, grpcport, None):
            return None

        try:
            sessions = self.sdk.sessions.QuerySessionsForAccount(address)
        except Exception as e:
            print(f"get_sessions: {str(e)}")
            return None

        # The current chain packs every session in a google.protobuf.Any, the
        # older one answers with the concrete message
        sessions = self.unpack_sessions(sessions)

        print(f"get_sessions: {len(sessions)} session(s) for {address}")
        return sessions

    def get_balance(self, address):
        Request = HTTPRequests.MakeRequest()
        http = Request.hadapter()
        endpoint = HTTParams.BALANCES_ENDPOINT + address
        CoinDict = {'dvpn' : 0, 'scrt' : 0, 'dec'  : 0, 'atom' : 0, 'osmo' : 0, 'nam' : 0}
        #CoinDict = {'tsent' : 0, 'scrt' : 0, 'dec'  : 0, 'atom' : 0, 'osmo' : 0}
        CONFIG = MeileConfig.read_configuration(MeileConfig.CONFFILE)
        self.API = CONFIG['network'].get('api', HTTParams.APIURL)
        try:
            r = http.get(self.API + endpoint)
            coinJSON = r.json()
        except:
            return None

        try:
            for coin in coinJSON['balances']:
                if "udvpn" in coin['denom']:
                #if "tsent" in coin['denom']:
                    CoinDict['dvpn'] = round(float(float(coin['amount']) /IBCTokens.SATOSHI),6)
                    #CoinDict['tsent'] = round(float(float(coin['amount']) /IBCTokens.SATOSHI),4)
                elif IBCTokens.IBCSCRT in coin['denom']:
                    CoinDict['scrt'] = round(float(float(coin['amount']) /IBCTokens.SATOSHI),6)
                elif IBCTokens.IBCDEC in coin['denom']:
                    CoinDict['dec'] = round(float(float(coin['amount']) /IBCTokens.SATOSHI),6)
                elif IBCTokens.IBCATOM in coin['denom']:
                    CoinDict['atom'] = round(float(float(coin['amount']) /IBCTokens.SATOSHI),6)
                elif IBCTokens.IBCOSMO in coin['denom']:
                    CoinDict['osmo'] = round(float(float(coin['amount']) /IBCTokens.SATOSHI),6)
                elif IBCTokens.IBCNAM in coin['denom']:
                    CoinDict['nam'] = round(float(float(coin['amount']) /IBCTokens.SATOSHI),6)
        except Exception as e:
            print(str(e))
            return None
        return CoinDict
    
    def get_ip_address(self):
        try:
            resolver = DNSRequests.MakeDNSRequest(domain=HTTParams.IPAPIDNS, timeout=5, lifetime=6.5)
            ifconfig = resolver.DNSRequest()
            if ifconfig:
                print("%s:%s" % (HTTParams.IPAPIDNS, ifconfig))
                Request = HTTPRequests.MakeRequest(TIMEOUT=4)
                http = Request.hadapter()
                req = http.get(HTTParams.IPAPI)
                ifJSON = req.json()
                print(ifJSON)
                with open(path.join(ConfParams.KEYRINGDIR, 'ip-api.json'), 'w') as f:
                    f.write(json.dumps(ifJSON))
                return True
                
            else:
                print("Error resolving ip-api.com... defaulting...")
                with open(path.join(ConfParams.KEYRINGDIR, 'ip-api.json'), 'w') as f:
                    # An empty *object*: json.dumps('{}') wrote the string "{}"
                    # which made the GUI fail with "string indices must be
                    # integers" when it read the file back
                    f.write(json.dumps({}))
                return False
        except Exception as e:
            print(str(e))
            with open(path.join(ConfParams.KEYRINGDIR, 'ip-api.json'), 'w') as f:
                f.write(json.dumps({}))
            return False
                
    
        