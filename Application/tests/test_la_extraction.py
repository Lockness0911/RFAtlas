"""Logic analyser extraction parser tests."""

import unittest

from rfatlas.acquisition.la_extraction import (
    capture_complete,
    capture_confirmed,
    chunk_size_for_proc,
    merge_chunk_samples,
    parse_kernel_dump,
    parse_proc_dump,
    parse_smp_number,
    slice_export_supported,
    validate_chunk,
)


class LaExtractionTests(unittest.TestCase):

    def test_capture_confirmed_kernel_log(self):
        text = "[BB][LA Query OK] cnt:1\n[BB]smp_num=(32768)\n"
        self.assertTrue(capture_confirmed(text))

    def test_parse_smp_number(self):
        text = "[BB]smp_num=(32768)\n[LA Data Dump] smp_number = 32768\n"
        self.assertEqual(parse_smp_number(text), 32768)

    def test_parse_proc_slice_dump(self):
        raw = (
            "[LA slice] 0..2 of 32768\n"
            "Dump_Start\n"
            "aabbccddeeff0011\n"
            "2233445566778899\n"
            "Dump_End\n"
        )
        parsed = parse_proc_dump(raw)
        self.assertTrue(slice_export_supported(raw))
        self.assertEqual(parsed.samples, [
            "aabbccddeeff0011",
            "2233445566778899",
        ])
        validate_chunk(parsed, offset=0, requested=2)

    def test_parse_kernel_dump(self):
        raw = (
            "Dump_Start\n"
            "[BB]0123456789abcdef\n"
            "[BB]fedcba9876543210\n"
            "Dump_End\n"
        )
        parsed = parse_kernel_dump(raw)
        self.assertEqual(len(parsed.samples), 2)

    def test_merge_chunks(self):
        merged = merge_chunk_samples([["aa" * 8], ["bb" * 8]])
        self.assertEqual(len(merged), 2)

    def test_capture_complete(self):
        self.assertTrue(
            capture_complete(
                retained=100,
                expected=100,
                dump_started=True,
                dump_ended=True,
            )
        )
        self.assertFalse(
            capture_complete(
                retained=50,
                expected=100,
                dump_started=True,
                dump_ended=True,
            )
        )

    def test_chunk_size_reasonable(self):
        self.assertGreater(chunk_size_for_proc(), 200)
        self.assertLess(chunk_size_for_proc(), 500)


if __name__ == "__main__":
    unittest.main()