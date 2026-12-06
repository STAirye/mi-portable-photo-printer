"""Protocol framing tests: build_frame / parse_frames round-trip and edge cases."""

from __future__ import annotations

import unittest

from mizink.protocol import (
    CH_JSON, ENC_JSON, ENCTYPE_MIJIA, HEAD, REQUEST, RESPONSE, TAIL,
    build_frame, parse_frames,
)


class BuildFrameTests(unittest.TestCase):
    def test_round_trip(self):
        body = b"\x01\x02\x03hello"
        frame = build_frame(CH_JSON, REQUEST, ENC_JSON, 42, body, ENCTYPE_MIJIA,
                            pkg_total=1, pkg_num=1, arc_sn=0)
        frames, left = parse_frames(frame)
        self.assertEqual(len(frames), 1)
        self.assertEqual(left, b"")
        f = frames[0]
        self.assertEqual(f.channel, CH_JSON)
        self.assertEqual(f.interactive, REQUEST)
        self.assertEqual(f.encoding, ENC_JSON)
        self.assertEqual(f.msg_sn, 42)
        self.assertEqual(f.enctype, ENCTYPE_MIJIA)
        self.assertEqual(f.pkg_total, 1)
        self.assertEqual(f.pkg_num, 1)
        self.assertEqual(f.body, body)
        self.assertTrue(f.checksum_ok)

    def test_frame_layout(self):
        frame = build_frame(CH_JSON, REQUEST, ENC_JSON, 1, b"ab", ENCTYPE_MIJIA)
        self.assertEqual(frame[0], HEAD)
        self.assertEqual(frame[-1], TAIL)
        self.assertEqual(len(frame), 22 + 2)  # header(20) + body(2) + checksum + tail

    def test_checksum_detects_corruption(self):
        frame = bytearray(build_frame(CH_JSON, REQUEST, ENC_JSON, 1, b"payload",
                                      ENCTYPE_MIJIA))
        frame[20] ^= 0xFF  # corrupt the first body byte
        frames, _ = parse_frames(bytes(frame))
        self.assertEqual(len(frames), 1)
        self.assertFalse(frames[0].checksum_ok)

    def test_parse_skips_leading_garbage(self):
        frame = build_frame(CH_JSON, REQUEST, ENC_JSON, 7, b"x", ENCTYPE_MIJIA)
        frames, left = parse_frames(b"\x00\x01\x02" + frame)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].msg_sn, 7)
        self.assertEqual(left, b"")

    def test_truncated_frame_is_leftover(self):
        frame = build_frame(CH_JSON, REQUEST, ENC_JSON, 1, b"abcdef", ENCTYPE_MIJIA)
        frames, left = parse_frames(frame[:-3])
        self.assertEqual(frames, [])
        self.assertEqual(left, frame[:-3])

    def test_0x7e_inside_body_does_not_split(self):
        body = b"a\x7eb"  # a HEAD byte inside the body must not confuse the parser
        frame = build_frame(CH_JSON, REQUEST, ENC_JSON, 3, body, ENCTYPE_MIJIA)
        frames, left = parse_frames(frame)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].body, body)
        self.assertEqual(left, b"")

    def test_bad_tail_yields_no_frame(self):
        frame = bytearray(build_frame(CH_JSON, REQUEST, ENC_JSON, 1, b"x", ENCTYPE_MIJIA))
        frame[-1] = 0x00  # break the tail marker
        frames, _ = parse_frames(bytes(frame))
        self.assertEqual(frames, [])

    def test_build_frame_rejects_long_body(self):
        # The body length is a 10-bit field (max 1023); a longer body must not be
        # silently mangled (F-16).
        with self.assertRaises(ValueError):
            build_frame(CH_JSON, REQUEST, ENC_JSON, 1, b"x" * 1024, ENCTYPE_MIJIA)

    def test_parse_skips_false_header(self):
        # A 0x7E followed by a wrong version byte is not a frame header (F-16).
        frame = build_frame(CH_JSON, REQUEST, ENC_JSON, 7, b"x", ENCTYPE_MIJIA)
        frames, left = parse_frames(b"\x7e\x00\x00" + frame)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].msg_sn, 7)
        self.assertEqual(left, b"")


class ResponseFrameTests(unittest.TestCase):
    def test_response_round_trip(self):
        # The fake printer replies with RESPONSE; make sure that parses too.
        body = b'{"id":1,"result":{}}'
        frame = build_frame(CH_JSON, RESPONSE, ENC_JSON, 9, body, ENCTYPE_MIJIA)
        frames, left = parse_frames(frame)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].interactive, RESPONSE)
        self.assertEqual(frames[0].body, body)
        self.assertTrue(frames[0].checksum_ok)


if __name__ == "__main__":
    unittest.main()
