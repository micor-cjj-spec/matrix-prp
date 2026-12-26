"""Review-only fixed GitHub receipt route; no listener or live entrypoint."""
import datetime
import http.client
import json
import math
import re
import ssl
from urllib.parse import urlencode

from host_receipt_outbox import OutboxError, receipt_id

HOST = "api.github.com"
ROOT = "/repos/micor-cjj-spec/matrix-prp/issues"
POST_PATH = ROOT + "/506/comments"
MAX_RESPONSE = 262144
MAX_DISCOVERY_RESPONSE = 1048576


def _finite_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite response number")
    return number


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


class ReceiptPublisher:
    """Credential supplied by a separately authorized publisher boundary.

    No redirect, proxy, retry, user-selected host/path or arbitrary body.
    Outbox.confirm must validate all returned metadata before success.
    """
    def __init__(self, token):
        if type(token) is not str or not re.fullmatch(r"[A-Za-z0-9_.-]{16,4096}", token):
            raise OutboxError("invalid publisher credential")
        self._token = token

    def _request(self, method, path, expected, body=None, *, discovery=False):
        conn = None
        try:
            conn = http.client.HTTPSConnection(HOST, timeout=15,
                                               context=ssl.create_default_context())
            conn.request(method, path, body=body, headers={
                "Authorization": "Bearer " + self._token,
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "User-Agent": "prp-host-receipt-v1",
                "X-GitHub-Api-Version": "2022-11-28",
            })
            with conn.getresponse() as response:
                if response.status != expected:
                    raise ValueError("unexpected status")
                limit = MAX_DISCOVERY_RESPONSE if discovery else MAX_RESPONSE
                if discovery and response.getheader("Link") is not None:
                    raise ValueError("incomplete discovery page")
                data = response.read(limit + 1)
                if not data or len(data) > limit:
                    raise ValueError("invalid response size")
                result = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs,
                                    parse_constant=_finite_number, parse_float=_finite_number)
                if discovery:
                    if type(result) is not list or len(result) >= 10 or not all(type(c) is dict for c in result):
                        raise ValueError("incomplete or invalid discovery page")
                elif type(result) is not dict:
                    raise ValueError("invalid response shape")
                return result
        except Exception:
            raise OutboxError("publisher request blocked or uncertain") from None
        finally:
            if conn is not None:
                conn.close()

    def post(self, body):
        receipt_id(body)
        return self._request("POST", POST_PATH, 201,
                             json.dumps({"body": body}, ensure_ascii=True).encode("ascii"))

    def lookup(self, comment_id):
        if type(comment_id) is not int or not 0 < comment_id < 2**63:
            raise OutboxError("invalid comment id")
        return self._request("GET", ROOT + "/comments/" + str(comment_id), 200)

    def discover(self, since):
        """Single bounded page; require exact-ID reconciliation if incomplete."""
        if type(since) is not int or not 0 < since < 253402300799:
            raise OutboxError("invalid discovery start")
        stamp = datetime.datetime.fromtimestamp(since, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        query = urlencode({"since": stamp, "per_page": 10, "page": 1})
        return self._request("GET", POST_PATH + "?" + query, 200, discovery=True)
