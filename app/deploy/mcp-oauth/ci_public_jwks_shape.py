"""CI-only public RSA JWKS shape validation; extracted from #130. No network, deployment or signature verification."""
import base64
import binascii

PRIVATE_FIELDS = {"d", "p", "q", "dp", "dq", "qi", "oth", "k"}

def validate_ci_public_jwks(jwks):
    if not isinstance(jwks, dict) or set(jwks) != {"keys"}:
        raise ValueError("JWKS_SHAPE_INVALID")
    keys = jwks["keys"]
    if not isinstance(keys, list) or not keys or len(keys) > 16:
        raise ValueError("JWKS_KEY_COUNT_INVALID")
    seen = set()
    material_seen = set()
    for key in keys:
        if not isinstance(key, dict) or PRIVATE_FIELDS.intersection(key):
            raise ValueError("JWKS_PRIVATE_OR_INVALID_KEY")
        if key.get("kty") != "RSA" or key.get("alg") != "RS256" or key.get("use") != "sig":
            raise ValueError("JWKS_KEY_TYPE_INVALID")
        kid = key.get("kid")
        if not isinstance(kid, str) or not kid.strip() or len(kid) > 256 or kid in seen:
            raise ValueError("JWKS_KID_INVALID_OR_DUPLICATE")
        seen.add(kid)
        decoded = {}
        for name in ("n", "e"):
            value = key.get(name)
            if not isinstance(value, str) or not value or len(value) > (1366 if name == "n" else 6) or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for ch in value):
                raise ValueError("JWKS_RSA_PARAMETER_INVALID")
            try:
                raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
            except (ValueError, binascii.Error):
                raise ValueError("JWKS_RSA_PARAMETER_INVALID") from None
            if not raw or raw[0] == 0 or base64.urlsafe_b64encode(raw).rstrip(b"=").decode() != value:
                raise ValueError("JWKS_RSA_PARAMETER_NOT_CANONICAL")
            decoded[name] = int.from_bytes(raw, "big")
        if decoded["n"].bit_length() < 2048 or decoded["n"].bit_length() > 8192:
            raise ValueError("JWKS_RSA_MODULUS_SIZE_INVALID")
        if decoded["e"] < 3 or decoded["e"] % 2 == 0 or decoded["e"] > 2**32 - 1:
            raise ValueError("JWKS_RSA_EXPONENT_INVALID")
        material = (decoded["n"], decoded["e"])
        if material in material_seen:
            raise ValueError("JWKS_DUPLICATE_KEY_MATERIAL")
        material_seen.add(material)
