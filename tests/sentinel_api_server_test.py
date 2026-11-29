#!/usr/bin/env python3
'''
Standalone test for the cache-server discovery/loading logic of
cli/sentinel.py (get_api_server / get_nodes).

The Kivy stack of the app is not imported here: the heavy imports of
sentinel.py are replaced with small stand-ins and the module is loaded from
its file, so the real get_api_server()/get_nodes() code is exercised.  Run
with:

    python3 tests/sentinel_api_server_test.py
'''

import importlib.util
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SENTINEL = os.path.join(ROOT, 'src', 'cli', 'sentinel.py')

# The cache list as returned by
# https://aimokoivunen.mathnodes.com/api/cachelist
CACHE_LIST = [
    {"continent": "as", "country": "Singapore", "id": 2,
     "url": "https://metabase.bluefren.net/api/public/card/4a891454-51da-462a-a5df-e85ca17c05d5/query/json"},
    {"continent": "na", "country": "United States", "id": 4,
     "url": "https://cache.noncompliance.org/api/public/card/bf0411d7-552c-4418-9969-cece3226a489/query/json"},
    {"continent": "eu", "country": "Germany", "id": 5,
     "url": "https://metabase.mathnodes.com/api/public/card/bdff9cda-e0b8-417e-afd0-a8736a329914/query/json"},
    {"continent": "na", "country": "Canada", "id": 6,
     "url": "https://ungovernable.dev/api/public/card/1643a397-ddbd-48b1-89f7-396d16606eb5/query/json"},
]

NODE_APIS = [
    "https://ungovernable.dev/api/public/card/1643a397-ddbd-48b1-89f7-396d16606eb5/query/json",
    "https://metabase.mathnodes.com/api/public/card/bdff9cda-e0b8-417e-afd0-a8736a329914/query/json",
    "https://metabase.bluefren.net/api/public/card/4a891454-51da-462a-a5df-e85ca17c05d5/query/json",
    "https://cache.noncompliance.org/api/public/card/bf0411d7-552c-4418-9969-cece3226a489/query/json",
]

NODES_INFO_KEYS = [
    "Moniker", "Address", "Price", "Hourly Price", "Country", "City",
    "Latitude", "Longitude", "Download", "Upload", "Peers", "Max Peers",
    "Handshake", "Type", "Version", "ISP", "Score", "Votes", "Formula",
]

ONE_NODE = [{
    "moniker": "TestNode", "node_address": "sentnode1test", "gigabyte_prices": "1000000dvpn",
    "hourly_prices": "1000000dvpn", "country": "Germany", "city": "Berlin",
    "latitude": "52.5", "longitude": "13.4", "bandwidth_down": "10", "bandwidth_up": "10",
    "connected_peers": "1", "max_peers": "10", "handshake": "1", "node_type": 1,
    "node_version": "0.8.0-abc", "isp_type": "hosting", "score": "9", "votes": "3",
    "formula": "f",
}]



# --------------------------------------------------------------- stand-ins
class FakeResponse():
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError('HTTP %s' % self.status_code)


class FakeSession():
    '''Answers every GET from a handler and records the order of the calls.'''

    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self.request_timeouts = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        self.request_timeouts.append(kwargs.get('timeout'))
        return self.handler(url)


class FakeClock():
    '''A stand-in for the time module: every time() call advances the clock.'''

    def __init__(self, start=1000.0, step=3.0):
        self.t = start
        self.step = step

    def time(self):
        self.t += self.step
        return self.t


class FakeHTTPRequests():
    def __init__(self):
        self.handler = None
        self.session = None
        self.timeouts = []
        self.retries = []

    def MakeRequest(self, TIMEOUT=None, headers=None, RETRIES=2):
        self.timeouts.append(TIMEOUT)
        self.retries.append(RETRIES)
        return self

    def hadapter(self):
        self.session = FakeSession(self.handler)
        return self.session


class FakeTree():
    def __init__(self):
        self.nodes = {}

    def create_node(self, tag, identifier, parent=None, data=None):
        self.nodes[identifier] = {'tag': tag, 'parent': parent, 'data': data}

    def contains(self, identifier):
        return identifier in self.nodes

    def show(self):
        pass


def build_stubs():
    modules = {}

    treelib = types.ModuleType('treelib')
    treelib.Tree = FakeTree
    treelib_exc = types.ModuleType('treelib.exceptions')

    class DuplicatedNodeIdError(Exception):
        pass

    treelib_exc.DuplicatedNodeIdError = DuplicatedNodeIdError
    treelib.exceptions = treelib_exc
    modules['treelib'] = treelib
    modules['treelib.exceptions'] = treelib_exc

    geography = types.ModuleType('geography')
    continents = types.ModuleType('geography.continents')

    class OurWorld():
        our_world = None

    continents.OurWorld = OurWorld
    geography.continents = continents
    modules['geography'] = geography
    modules['geography.continents'] = continents

    conf = types.ModuleType('conf')
    meile_config = types.ModuleType('conf.meile_config')

    class MeileGuiConfig():
        BASEBINDIR = '/tmp'
        BASEDIR = '/tmp'
        CONFFILE = '/tmp/meile-config.ini'

        def read_configuration(self, conffile):
            return {'network': {'mnapi': 'https://aimokoivunen.mathnodes.com', 'rpc': 'rpc'}}

    meile_config.MeileGuiConfig = MeileGuiConfig
    conf.meile_config = meile_config
    modules['conf'] = conf
    modules['conf.meile_config'] = meile_config

    typedef = types.ModuleType('typedef')
    konstants = types.ModuleType('typedef.konstants')

    class ConfParams():
        BASEBINDIR = '/tmp'
        PATH = '/usr/bin'

    class HTTParams():
        SERVER_URL = 'https://aimokoivunen.mathnodes.com'
        CACHE_ENDPOINT = '/api/cachelist'
        IPAPI = 'http://ip-api.com/json'
        NODE_API = NODE_APIS[0]
        NODE_APIS = NODE_APIS
        RPC = 'https://rpc.mathnodes.com:443'
        GRPC = 'grpc.mathnodes.com:443'

    class IBCTokens():
        IBCCOINS = []
        SATOSHI = 1000000
        UNITTOKEN = {'dvpn': 'dvpn'}

    class TextStrings():
        pass

    class NodeKeys():
        NodesInfoKeys = NODES_INFO_KEYS
        SubsInfoKeys = ["ID", "Owner", "Plan", "Expiry", "Denom", "Node", "Price", "Deposit", "Free", "Status"]
        FinalSubsKeys = ["ID", "Moniker", "Node", "Price", "Deposit", "Country", "Allocated", "Consumed", "Type", "Plan", "Expiry"]
        ProtocolTypes = ["WireGuard", "V2Ray", "OpenVPN", "XRay", "AmneziaWG", "Hysteria2"]

    class Arch():
        WINDOWS = 'Windows'
        LINUX = 'Linux'

    for name, value in (('ConfParams', ConfParams), ('HTTParams', HTTParams), ('IBCTokens', IBCTokens),
                        ('TextStrings', TextStrings), ('NodeKeys', NodeKeys), ('Arch', Arch)):
        setattr(konstants, name, value)
    typedef.konstants = konstants
    modules['typedef'] = typedef
    modules['typedef.konstants'] = konstants

    adapters = types.ModuleType('adapters')
    fake_http = FakeHTTPRequests()
    adapters.HTTPRequests = fake_http
    modules['adapters'] = adapters

    cli = types.ModuleType('cli')
    v2ray = types.ModuleType('cli.v2ray')
    v2ray.V2RayHandler = type('V2RayHandler', (), {})
    cli.v2ray = v2ray
    modules['cli'] = cli
    modules['cli.v2ray'] = v2ray

    helpers = types.ModuleType('helpers')
    helpers_inner = types.ModuleType('helpers.helpers')
    helpers_inner.format_byte_size = lambda *a, **k: ''
    helpers.helpers = helpers_inner
    modules['helpers'] = helpers
    modules['helpers.helpers'] = helpers_inner

    modules['mospy'] = types.ModuleType('mospy')

    grpc = types.ModuleType('grpc')
    grpc.RpcError = type('RpcError', (Exception,), {})
    grpc.StatusCode = type('StatusCode', (), {'NOT_FOUND': 1})
    grpc._channel = types.SimpleNamespace(_InactiveRpcError=Exception)
    modules['grpc'] = grpc

    sentinel_sdk = types.ModuleType('sentinel_sdk')
    sdk = types.ModuleType('sentinel_sdk.sdk')
    sdk.SDKInstance = type('SDKInstance', (), {})
    sdk_types = types.ModuleType('sentinel_sdk.types')
    sdk_types.PageRequest = type('PageRequest', (), {})
    sdk_types.Status = type('Status', (), {})
    sentinel_sdk.sdk = sdk
    sentinel_sdk.types = sdk_types
    modules['sentinel_sdk'] = sentinel_sdk
    modules['sentinel_sdk.sdk'] = sdk
    modules['sentinel_sdk.types'] = sdk_types

    return modules, fake_http


def load_sentinel(handler):
    modules, fake_http = build_stubs()
    fake_http.handler = handler
    saved = {name: sys.modules.get(name) for name in modules}
    sys.modules.update(modules)
    try:
        spec = importlib.util.spec_from_file_location('sentinel_under_test', SENTINEL)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        for name, value in saved.items():
            if value is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = value
    return module, fake_http



# --------------------------------------------------------------- the tests
def test_get_nodes_all_servers_fail():
    '''Every cache server fails: get_nodes must return (no infinite loop).'''
    def handler(url):
        raise RuntimeError('boom')

    module, fake_http = load_sentinel(handler)
    tree = module.NodeTreeData(None)
    tree.get_api_server = lambda: NODE_APIS[0]

    tree.get_nodes('13s')

    # It tried the geo server first, then every hard coded one, exactly once.
    assert fake_http.session.calls == NODE_APIS, fake_http.session.calls
    # The app still loads: only the root node exists.
    assert 'sentinel' in tree.NodeTree.nodes
    assert len(tree.NodeTree.nodes) == 1
    print('PASS test_get_nodes_all_servers_fail')


def test_get_nodes_falls_back_to_next_server():
    '''First server fails, the second answers: nodes are loaded.'''
    calls = []

    def handler(url):
        calls.append(url)
        if url == NODE_APIS[0]:
            raise RuntimeError('boom')
        return FakeResponse(ONE_NODE)

    module, fake_http = load_sentinel(handler)
    tree = module.NodeTreeData(None)
    tree.get_api_server = lambda: NODE_APIS[0]

    tree.get_nodes('13s')

    assert calls == [NODE_APIS[0], NODE_APIS[1]], calls
    assert 'sentnode1test' in tree.NodeTree.nodes
    print('PASS test_get_nodes_falls_back_to_next_server')


def test_get_nodes_empty_response_is_skipped():
    '''An empty (but valid) response is treated as a failure and skipped.'''
    calls = []

    def handler(url):
        calls.append(url)
        if url == NODE_APIS[0]:
            return FakeResponse([])
        return FakeResponse(ONE_NODE)

    module, fake_http = load_sentinel(handler)
    tree = module.NodeTreeData(None)
    tree.get_api_server = lambda: NODE_APIS[0]

    tree.get_nodes('13s')

    assert calls == [NODE_APIS[0], NODE_APIS[1]], calls
    assert 'sentnode1test' in tree.NodeTree.nodes
    print('PASS test_get_nodes_empty_response_is_skipped')


def test_get_nodes_uses_short_timeout_without_retries():
    '''get_nodes must use a 7s timeout and no adapter retries.'''
    module, fake_http = load_sentinel(lambda url: FakeResponse(ONE_NODE))
    tree = module.NodeTreeData(None)
    tree.get_api_server = lambda: NODE_APIS[0]

    tree.get_nodes('13s')

    assert fake_http.timeouts == [7], fake_http.timeouts
    assert fake_http.retries == [0], fake_http.retries
    # the attempt itself is bounded by the remaining budget (<= 7s)
    request_timeout = fake_http.session.request_timeouts[0]
    assert request_timeout is not None and 0 < request_timeout <= 7, request_timeout
    print('PASS test_get_nodes_uses_short_timeout_without_retries')


def test_get_api_server_ipapi_failure_uses_hardcoded_list():
    '''IP-API fails: a random hard coded cache server is returned.'''
    def handler(url):
        raise RuntimeError('ip-api blocked')

    module, fake_http = load_sentinel(handler)
    tree = module.NodeTreeData(None)

    server = tree.get_api_server()

    assert server in NODE_APIS, server
    # only the IP-API call was attempted, the cache list was not queried
    assert fake_http.session.calls == ['http://ip-api.com/json'], fake_http.session.calls
    assert fake_http.timeouts == [3], fake_http.timeouts
    assert fake_http.retries == [0], fake_http.retries
    print('PASS test_get_api_server_ipapi_failure_uses_hardcoded_list')


def test_get_api_server_cachelist_failure_uses_hardcoded_list():
    '''Cache list query fails: a random hard coded cache server is returned.'''
    def handler(url):
        if url == 'http://ip-api.com/json':
            return FakeResponse({'country': 'Germany'})
        raise RuntimeError('cache list blocked')

    module, fake_http = load_sentinel(handler)
    module.OurWorld.our_world = type('W', (), {'get_country_continent_code': lambda self, c: 'eu'})()
    tree = module.NodeTreeData(None)

    server = tree.get_api_server()

    assert server in NODE_APIS, server
    print('PASS test_get_api_server_cachelist_failure_uses_hardcoded_list')


def test_get_api_server_geo_match():
    '''IP-API works: a cache server of the client continent is returned.'''
    def handler(url):
        if url == 'http://ip-api.com/json':
            return FakeResponse({'country': 'Germany'})
        return FakeResponse(CACHE_LIST)

    module, fake_http = load_sentinel(handler)
    module.OurWorld.our_world = type('W', (), {'get_country_continent_code': lambda self, c: 'eu'})()
    tree = module.NodeTreeData(None)

    server = tree.get_api_server()

    assert server == 'https://metabase.mathnodes.com/api/public/card/bdff9cda-e0b8-417e-afd0-a8736a329914/query/json', server
    print('PASS test_get_api_server_geo_match')


def test_get_api_server_no_continent_match_does_not_crash():
    '''No cache server for the continent: falls back, no ValueError.'''
    def handler(url):
        if url == 'http://ip-api.com/json':
            return FakeResponse({'country': 'Antarctica'})
        return FakeResponse(CACHE_LIST)

    module, fake_http = load_sentinel(handler)
    module.OurWorld.our_world = type('W', (), {'get_country_continent_code': lambda self, c: 'an'})()
    tree = module.NodeTreeData(None)

    server = tree.get_api_server()

    assert server in NODE_APIS, server
    print('PASS test_get_api_server_no_continent_match_does_not_crash')


def test_get_nodes_budget_caps_total_time():
    '''A hanging cache server must not push the lookup past LOAD_BUDGET.'''
    def handler(url):
        raise RuntimeError('boom')

    module, fake_http = load_sentinel(handler)
    module.time = FakeClock(start=1000.0, step=3.0)  # 3s per loop iteration
    tree = module.NodeTreeData(None)
    tree.get_api_server = lambda: NODE_APIS[0]

    tree.get_nodes('13s')

    # start=1003, then 4s and 1s are left for two attempts; the third iteration
    # sees a negative budget and stops the loop.
    assert fake_http.session.calls == [NODE_APIS[0], NODE_APIS[1]], fake_http.session.calls
    assert fake_http.session.request_timeouts == [4.0, 1.0], fake_http.session.request_timeouts
    print('PASS test_get_nodes_budget_caps_total_time')



if __name__ == '__main__':
    test_get_nodes_all_servers_fail()
    test_get_nodes_falls_back_to_next_server()
    test_get_nodes_empty_response_is_skipped()
    test_get_nodes_uses_short_timeout_without_retries()
    test_get_nodes_budget_caps_total_time()
    test_get_api_server_ipapi_failure_uses_hardcoded_list()
    test_get_api_server_cachelist_failure_uses_hardcoded_list()
    test_get_api_server_geo_match()
    test_get_api_server_no_continent_match_does_not_crash()
    print('ALL TESTS PASSED')

