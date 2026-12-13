#!/usr/bin/env python3
"""Offline deterministic RSA integer shape fixtures, not cryptographic strength tests."""
import base64
import copy
import unittest
from ci_public_jwks_shape import validate_ci_public_jwks

def b64(value):
    return base64.urlsafe_b64encode(value.to_bytes((value.bit_length()+7)//8, "big")).rstrip(b"=").decode()

class InlineJwksReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        n = (1 << 2047) | 1
        cls.key = {"kty":"RSA","use":"sig","alg":"RS256","kid":"test-key",
                   "n":b64(n),"e":b64(65537)}

    def test_valid_nonmutating(self):
        doc = {"keys": [self.key, dict(self.key, kid="next", n=b64((1 << 8191) | 3), e=b64(2**32-1))]}
        before = copy.deepcopy(doc)
        self.assertIsNone(validate_ci_public_jwks(doc))
        self.assertEqual(doc, before)

    def test_reject_invalid(self):
        mutations = [
            None, {}, {"keys": []}, {"keys": "x"}, {"keys": [None]},
            {"keys": [self.key]*17}, {"keys": [self.key], "extra": 1}, {"keys":[self.key,self.key]},
            {"keys":[dict(self.key,kid="different"),self.key]},
            {"keys":[dict(self.key,d="private")]}, {"keys":[dict(self.key,k="private")]},
            {"keys":[dict(self.key,kid=" ")]}, {"keys":[dict(self.key,kid="x"*257)]},
            {"keys":[dict(self.key,n=b64(1<<8192))]}, {"keys":[dict(self.key,e=b64(2**32+1))]},
            {"keys":[dict(self.key,n="A"*1367)]}, {"keys":[dict(self.key,e="A"*7)]},
            {"keys":[dict(self.key,alg="HS256")]},
            {"keys":[dict(self.key,kid="")]},
            {"keys":[dict(self.key,n="!!!")]},
            {"keys":[dict(self.key,n="AQ")]},
            {"keys":[dict(self.key,e="Ag")]},
            {"keys":[dict(self.key,e="AQ")]},
            {"keys":[dict(self.key,n="AA"+self.key["n"])]},
            {"keys":[dict(self.key,e="AAEAAQ")]},
            {"keys":[dict(self.key,n=self.key["n"]+"=")]},
            {"keys":[dict(self.key,kty="EC")]},
            {"keys":[dict(self.key,use="enc")]},
        ]
        for value in mutations:
            with self.subTest(value=str(value)[:90]):
                with self.assertRaises(ValueError):
                    validate_ci_public_jwks(value)

if __name__ == "__main__":
    unittest.main()
