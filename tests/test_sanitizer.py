from __future__ import annotations

import unittest

from tools.sanitizer import sanitize_text


class SanitizerTest(unittest.TestCase):
    def test_masks_tokens_phone_and_id_card(self):
        text = "token=abcdefghijklmnopqrstuvwxyz1234567890 phone 13800138000 id 110101199001011234"
        sanitized = sanitize_text(text)

        self.assertNotIn("abcdefghijklmnopqrstuvwxyz1234567890", sanitized)
        self.assertNotIn("13800138000", sanitized)
        self.assertNotIn("110101199001011234", sanitized)
        self.assertIn("token=***", sanitized)


if __name__ == "__main__":
    unittest.main()
