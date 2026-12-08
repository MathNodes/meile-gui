#!/usr/bin/env python3
'''
Standalone test for helpers.helpers.resolve_node_identity(), the helper that
keeps the identity of the node a connection is being made to (moniker,
address, protocol) around while the tunnel is coming up.

The Kivy stack of the app is not imported here: the helper is loaded from its
file, so the real code is exercised.  Run with:

    python3 tests/resolve_node_identity_test.py
'''

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HELPERS = os.path.join(ROOT, 'src', 'helpers', 'helpers.py')

# MainWindow.clear_node_carousel() leaves exactly this behind, and every one of
# those Nones used to end up in a Kivy text widget of the map.
CLEARED_CAROUSEL_DATA = {"moniker": None, "address": None, "gb_prices": None,
                         "hr_prices": None, "protocol": None}

FULL_CAROUSEL_DATA = {"moniker": "Node A", "address": "sentnode1abc",
                      "gb_prices": "1000000dvpn", "hr_prices": "1000000dvpn",
                      "protocol": "WireGuard"}


def load_helpers():
    spec = importlib.util.spec_from_file_location('meile_helpers', HELPERS)
    module = importlib.util.module_from_spec(spec)
    sys.modules['meile_helpers'] = module
    spec.loader.exec_module(module)
    return module


helpers = load_helpers()


def test_full_carousel_data_is_returned_as_is():
    assert helpers.resolve_node_identity(FULL_CAROUSEL_DATA) == \
        ("Node A", "sentnode1abc", "WireGuard")
    print('PASS test_full_carousel_data_is_returned_as_is')


def test_cleared_carousel_data_never_yields_none():
    '''The regression: a carousel that was cleared while connecting handed None
    to the map widgets, which raise on it.'''
    moniker, address, protocol = helpers.resolve_node_identity(
        CLEARED_CAROUSEL_DATA, "V2Ray")
    assert moniker == "", moniker
    assert address == "", address
    assert protocol == "V2Ray", protocol
    print('PASS test_cleared_carousel_data_never_yields_none')


def test_missing_carousel_data_uses_the_protocol_argument():
    assert helpers.resolve_node_identity(None, "Hysteria2") == ("", "", "Hysteria2")
    assert helpers.resolve_node_identity({}, "XRay") == ("", "", "XRay")
    print('PASS test_missing_carousel_data_uses_the_protocol_argument')


def test_moniker_falls_back_to_the_address():
    moniker, address, protocol = helpers.resolve_node_identity(
        {"moniker": None, "address": "sentnode1abc", "protocol": "XRay"})
    assert (moniker, address, protocol) == ("sentnode1abc", "sentnode1abc", "XRay")
    print('PASS test_moniker_falls_back_to_the_address')


def test_carousel_protocol_wins_over_the_argument():
    '''The plan flow connects with the protocol of the carousel, the Sessions
    and subscription flows pass theirs in.'''
    assert helpers.resolve_node_identity(CLEARED_CAROUSEL_DATA, "WireGuard")[2] == "WireGuard"
    assert helpers.resolve_node_identity(FULL_CAROUSEL_DATA, "V2Ray")[2] == "WireGuard"
    print('PASS test_carousel_protocol_wins_over_the_argument')


def test_every_value_is_a_string():
    '''The map widgets are Kivy TextInputs, so the values have to be strings.'''
    moniker, address, protocol = helpers.resolve_node_identity(
        {"moniker": 42, "address": 7, "protocol": None}, None)
    assert (moniker, address, protocol) == ("42", "7", "")
    for value in (moniker, address, protocol):
        assert isinstance(value, str), type(value)
    print('PASS test_every_value_is_a_string')


if __name__ == '__main__':
    test_full_carousel_data_is_returned_as_is()
    test_cleared_carousel_data_never_yields_none()
    test_missing_carousel_data_uses_the_protocol_argument()
    test_moniker_falls_back_to_the_address()
    test_carousel_protocol_wins_over_the_argument()
    test_every_value_is_a_string()
    print('ALL TESTS PASSED')
