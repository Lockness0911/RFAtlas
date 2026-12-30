"""Scope proc parsing tests."""

import unittest

from rfatlas.acquisition.scope_extraction import (
    parse_scope_slice_hex,
    parse_scope_stat,
)


class ScopeExtractionTests(unittest.TestCase):

    def test_parse_stat(self):
        text = "[Scope RX] bytes=128 pkts=2 truncated=0 cap=262144\n"
        stat = parse_scope_stat(text)
        self.assertIsNotNone(stat)
        assert stat is not None
        self.assertEqual(stat.bytes, 128)
        self.assertEqual(stat.pkts, 2)

    def test_parse_slice(self):
        text = (
            "[Scope slice] 0..4 of 128\n"
            "ScopeDump_Start\n"
            "aabbccddeeff001122\n"
            "ScopeDump_End\n"
        )
        data = parse_scope_slice_hex(text)
        self.assertEqual(data.hex(), "aabbccddeeff001122")


if __name__ == "__main__":
    unittest.main()