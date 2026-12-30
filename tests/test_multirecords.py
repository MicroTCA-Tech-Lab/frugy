"""
SPDX-License-Identifier: BSD-3-Clause
Copyright (c) 2020 Deutsches Elektronen-Synchrotron DESY.
See LICENSE.txt for license details.
"""

import unittest
from frugy.multirecords import MultirecordArea, MultirecordEntry
from frugy.multirecords_fmc import FmcMainDefinition
from frugy.multirecords_picmg import ModuleCurrentRequirements, PowerModuleCapability
from frugy.multirecords_vita import ChassisAddressTable, ChassisManagerIpConnection

class TestPicmg(unittest.TestCase):
    def test_module_current(self):
        mcr = ModuleCurrentRequirements({
            'current_draw': 7.5
        })
        self.assertEqual(mcr.serialize(), b'\xc0\x02\x06\x14$Z1\x00\x16\x00K')

    def test_power_module_capability(self):
        # Record of a N.A.T. NAT-PM-DC840, the last one in its FRU
        raw = bytes.fromhex('c082079027 5a31002700 bc02')
        area = MultirecordArea([{
                'type': 'PowerModuleCapability',
                'max_current_output': 70.0
            }
        ])
        self.assertEqual(area.serialize(), raw)

        decoded, remainder, end_of_list = MultirecordEntry.deserialize(raw)
        self.assertEqual(remainder, b'')
        self.assertTrue(end_of_list)
        self.assertEqual(decoded.to_dict(), {
            'type': 'PowerModuleCapability',
            'max_current_output': 70.0
        })


class TestMultirecord(unittest.TestCase):
    def test_multi(self):
        mr = MultirecordArea([{
                'type': 'ModuleCurrentRequirements',
                'current_draw': 7.5
            }
        ])
        self.assertEqual(mr.serialize(), b'\xc0\x82\x06\x14\xa4Z1\x00\x16\x00K')


class TestFmc(unittest.TestCase):
    def test_vadatech_connector_bit_order(self):
        definition = FmcMainDefinition({
            'module_size': 'single_width',
            'p1_connector_size': 'lpc',
            'p2_connector_size': 'not_fitted',
            'clock_direction': 'm2c',
            'p1_a_num_signals': 68,
            'p1_b_num_signals': 0,
            'p2_a_num_signals': 0,
            'p2_b_num_signals': 0,
            'p1_gbt_num_trcv': 0,
            'p2_gbt_num_trcv': 0,
            'tck_max_clock': 0,
        })

        try:
            FmcMainDefinition.vadatech_workaround_enabled = False
            self.assertEqual(definition.serialize()[9], 0x0c)

            FmcMainDefinition.vadatech_workaround_enabled = True
            serialized = definition.serialize()
            self.assertEqual(serialized[9], 0x30)

            decoded, remainder, _ = MultirecordEntry.deserialize(serialized)
            self.assertEqual(remainder, b'')
            self.assertEqual(decoded.to_dict(), definition.to_dict())
        finally:
            FmcMainDefinition.vadatech_workaround_enabled = False


class TestVita(unittest.TestCase):
    def test_chassis_address_table(self):
        table = ChassisAddressTable({
            'chassis_identifier': 'VPX-1',
            'entries': [
                {'hardware_address': 0x10, 'site_number': 1,
                 'site_type': 'dedicated_chassis_manager'},
                {'hardware_address': 0x41, 'site_number': 0,
                 'site_type': 'front_loading_vpx_module'},
                {'hardware_address': 0x47, 'site_number': 1,
                 'site_type': 'fan_tray'},
            ]
        })
        serialized = table.serialize()
        payload = serialized[5:]
        # VITA manufacturer ID, record ID, format version, type/length
        self.assertEqual(payload[:6], b'\xac\x81\x00\x10\x00\xc5')
        # the identifier padded to 20 bytes, the count and the entries
        self.assertEqual(payload[6:26], b'VPX-1' + b'\x00' * 15)
        self.assertEqual(payload[26:], b'\x03\x10\x01\x03\x41\x00\x00'
                         b'\x47\x01\x04')
        self.assertEqual(serialized[2], len(payload))

        decoded, remainder, _ = MultirecordEntry.deserialize(serialized)
        self.assertEqual(remainder, b'')
        self.assertIsInstance(decoded, ChassisAddressTable)
        self.assertEqual(decoded.to_dict(), table.to_dict())
        self.assertEqual(decoded.to_dict()['entries'][2]['site_type'],
                         'fan_tray')

    def test_chassis_identifier_too_long(self):
        table = ChassisAddressTable({'chassis_identifier': 'X' * 21})
        with self.assertRaises(ValueError):
            table.serialize()

    def test_chassis_manager_ip_connection(self):
        record = ChassisManagerIpConnection({
            'ip_address': '192.168.0.10',
            'default_gateway': '192.168.0.1',
            'subnet_mask': '255.255.255.0',
        })
        serialized = record.serialize()
        payload = serialized[5:]
        # VITA manufacturer ID, record ID 13h, format version, then the
        # addresses MS byte first
        self.assertEqual(payload, b'\xac\x81\x00\x13\x00'
                         b'\xc0\xa8\x00\x0a\xc0\xa8\x00\x01\xff\xff\xff\x00')
        decoded, remainder, _ = MultirecordEntry.deserialize(serialized)
        self.assertEqual(remainder, b'')
        self.assertEqual(decoded.to_dict()['ip_address'], '192.168.0.10')

    def test_too_many_entries(self):
        table = ChassisAddressTable({'entries': [{}] * 256})
        with self.assertRaises(ValueError):
            table.serialize()

    def _corrupt(self, offset, value):
        serialized = bytearray(ChassisAddressTable({
            'chassis_identifier': 'VPX-1'}).serialize())
        serialized[offset] = value
        # fix up the record and header checksums
        serialized[3] = (-sum(serialized[5:])) & 0xff
        serialized[4] = (-sum(serialized[:4])) & 0xff
        return bytes(serialized)

    def test_corrupt_identifier_length(self):
        # type/length byte claims 24 bytes
        with self.assertLogs(level='WARNING'):
            decoded, _, _ = MultirecordEntry.deserialize(
                self._corrupt(10, 0xd8))
        self.assertIsNone(decoded)

    def test_unsupported_identifier_format(self):
        # 6-bit ASCII instead of 8-bit ASCII
        with self.assertLogs(level='WARNING'):
            decoded, _, _ = MultirecordEntry.deserialize(
                self._corrupt(10, 0x85))
        self.assertIsNone(decoded)

    def test_empty_payload(self):
        record = ChassisManagerIpConnection()
        serialized = bytearray(record.serialize()[:10])
        serialized[2] = 5
        serialized[3] = (-sum(serialized[5:])) & 0xff
        serialized[4] = (-sum(serialized[:4])) & 0xff
        with self.assertLogs(level='WARNING'):
            decoded, remainder, _ = MultirecordEntry.deserialize(
                bytes(serialized))
        self.assertIsNone(decoded)
        self.assertEqual(remainder, b'')


if __name__ == '__main__':
    unittest.main()
