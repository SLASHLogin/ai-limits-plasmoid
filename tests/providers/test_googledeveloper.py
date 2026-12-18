#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest
from urllib.parse import parse_qs

from testkit import ProviderTestCase, fixture

ORIGIN = "https://me.developers.google.com"
COOKIE = "SID=sid-secret; __Secure-1PSID=psid-secret"
OTHER = [3, 1, None, None, None, None, None, None, [2]]
UNAPPLIED = [19, 2, None, None, None, None, None, None, [1], [None, None, 0, 2]]


def page(account):
    return f"GET {ORIGIN}/benefits?authuser={account}"


def rpc(account):
    return (f"POST {ORIGIN}/_/GoogleDeveloperProfile/data/batchexecute"
            f"?rpcids=Ro0AYc&source-path=%2Fbenefits&hl=en&authuser={account}&rt=c")


def envelope(benefits):
    chunks = [
        json.dumps([["di", 42], ["af.httprm", 41, "-1234567890", 7]]),
        json.dumps([["wrb.fr", "Ro0AYc", json.dumps(benefits) if benefits is not None else None, None, None, None, "generic"]]),
        json.dumps([["e", 4, None, None, 1234]]),
    ]
    return ")]}'\n\n" + "\n".join(f"{len(chunk)}\n{chunk}" for chunk in chunks) + "\n"


def account_page(email):
    return fixture("googledeveloper/benefits.html").replace("someone@example.com", email)


class GoogleDeveloperTest(ProviderTestCase):
    provider = "googledeveloper"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_google_session(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(config={"cookie": "NID=1"})))

    def test_applied_credit(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={
            page(0): fixture("googledeveloper/benefits.html"),
            rpc(0): envelope(fixture("googledeveloper/benefits.json")),
        })
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credit = self.window(record, "Cloud credit")
        self.assertEqual((credit["remaining"], credit["limit"], credit["currency"]), (87.5, 100, "USD"))
        self.assertEqual(record["detail"], "Expires 2027-11-07")
        post = self.transport.requests[1]
        fields = parse_qs(post["body"].decode())
        self.assertEqual(fields["at"], ["fixture-at-token:+/="])
        self.assertEqual(fields["f.req"], ['[[["Ro0AYc","[]",null,"generic"]]]'])
        self.assertEqual(post["headers"]["Referer"], f"{ORIGIN}/benefits")
        self.assertNoSecrets(record, "sid-secret", "someone@example.com", "fixture-at-token")

    def test_second_account_holds_the_credit(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={
            page(0): account_page("first@example.com"),
            rpc(0): envelope([[OTHER]]),
            page(1): account_page("second@example.com"),
            rpc(1): envelope(fixture("googledeveloper/benefits.json")),
        })
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"][0]["remaining"], 87.5)

    def test_rpc_error_skips_to_the_next_account_and_repeats_stop(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={
            page(0): account_page("first@example.com"),
            rpc(0): envelope(None),
            page(1): account_page("first@example.com"),
        })
        self.assertEqual(self.fetch(ctx)["state"], "forbidden")

    def test_unapplied_credit(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={
            page(0): fixture("googledeveloper/benefits.html"),
            rpc(0): envelope([[UNAPPLIED]]),
            page(1): (302, ""),
        })
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertIn("not applied", record["detail"])

    def test_signed_out_session(self):
        for answer in ((302, ""), (401, ""), "<html>Sign in</html>"):
            ctx = self.context(config={"cookie": COOKIE}, routes={page(0): answer})
            self.assertEqual(self.fetch(ctx)["state"], "unauthenticated", answer)

    def test_mixed_currencies_fail(self):
        benefits = fixture("googledeveloper/benefits.json")
        benefits[0][1][9][6][1][0] = "EUR"
        ctx = self.context(config={"cookie": COOKIE}, routes={
            page(0): fixture("googledeveloper/benefits.html"), rpc(0): envelope(benefits)})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rate_limited(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={page(0): (429, "")})
        self.assertEqual(self.fetch(ctx)["state"], "rateLimited")


if __name__ == "__main__":
    unittest.main()
