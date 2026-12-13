"""Review-only fixed GitHub receipt route; no listener or live entrypoint."""
import http.client
import json
import re
import ssl

from host_receipt_outbox import OutboxError, receipt_id

HOST = "api.github.com"
ROOT = "/repos/micor-cjj-spec/matrix-prp/issues"
POST_PATH = ROOT + "/506/comments"
MAX_RESPONSE = 262144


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

    def _request(self, method, path, expected, body=None):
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
                data = response.read(MAX_RESPONSE + 1)
                if not data or len(data) > MAX_RESPONSE:
                    raise ValueError("invalid response size")
                result = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs)
                if type(result) is not dict:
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
