#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import base64
import json
import unittest

from testkit import ProviderTestCase, fixture

RATE = "POST https://platform.stepfun.com/api/step.openapi.devcenter.Dashboard/QueryStepPlanRateLimit"
STATUS = "POST https://platform.stepfun.com/api/step.openapi.devcenter.Dashboard/GetStepPlanStatus"
PASSPORT = "POST https://platform.stepfun.com/passport/proto.api.passport.v1.PassportService/"
LANDING = "GET https://platform.stepfun.com"


def jwt(claims):
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJIUzI1NiJ9.{payload}.sig"


def pair(access, refresh):
    return {"accessToken": {"raw": access}, "refreshToken": {"raw": refresh}}


def login_routes(**extra):
    routes = {
        LANDING: (200, "<html></html>", {"Set-Cookie": "INGRESSCOOKIE=ingress-fixture; Path=/; HttpOnly"}),
        PASSPORT + "RegisterDevice": pair("anon-access", "anon-refresh"),
        PASSPORT + "SignInByPassword": pair("login-access", "login-refresh"),
        STATUS: fixture("stepfun/plan_status.json"),
    }
    routes.update(extra)
    return routes


class StepFunTest(ProviderTestCase):
    provider = "stepfun"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(env={"STEPFUN_USERNAME": "only-user"})))

    def test_pasted_token_reads_rate_windows(self):
        refresh_half = jwt({"device_id": "device-fixture"})
        token = f"access-part...{refresh_half}"
        ctx = self.context(config={"token": f"Oasis-Token={token}; other=1"},
                           routes={RATE: fixture("stepfun/rate_limit.json"), STATUS: fixture("stepfun/plan_status.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d"])
        five = self.window(record, "5h")
        self.assertAlmostEqual(five["usedPercentage"], 20.0)
        self.assertEqual(five["resetAt"], "2026-12-01T15:00:00+00:00")
        self.assertAlmostEqual(self.window(record, "7d")["usedPercentage"], 65.0)
        self.assertEqual(self.window(record, "7d")["resetAt"], "2026-12-05T00:00:00+00:00")
        self.assertEqual(record["detail"], "Plus")
        request = self.transport.requests[0]
        self.assertEqual(request["headers"]["Cookie"], f"Oasis-Token={token}; Oasis-Webid=device-fixture")
        self.assertEqual(request["headers"]["oasis-webid"], "device-fixture")
        self.assertEqual(request["body"], b"{}")
        self.assertNoSecrets(record, token)

    def test_credit_plan_weights_buckets(self):
        ctx = self.context(env={"STEPFUN_TOKEN": "tok"},
                           routes={RATE: fixture("stepfun/rate_limit_credit.json"), STATUS: (500, "")})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Credits"])
        credits = self.window(record, "Credits")
        self.assertAlmostEqual(credits["usedPercentage"], 20.0)
        self.assertEqual(credits["resetAt"], "2027-01-01T00:00:00+00:00")
        self.assertEqual(record["detail"], "")

    def test_credit_plan_without_bucket_sizes_uses_subscription_rate(self):
        payload = fixture("stepfun/rate_limit_credit.json")
        payload["plan_credit_rate_limit"]["credit_buckets"][1]["credit_total"] = "0"
        payload["plan_credit_rate_limit"]["subscription_credit_reset_time"] = "0"
        ctx = self.context(env={"STEPFUN_TOKEN": "tok"}, routes={RATE: payload, STATUS: {}})
        credits = self.window(self.normalized(ctx), "Credits")
        self.assertAlmostEqual(credits["usedPercentage"], 10.0)
        self.assertIsNone(credits["resetAt"])

    def test_password_sign_in(self):
        ctx = self.context(config={"username": "user@example.test", "password": "pw-secret"},
                           routes=login_routes(**{RATE: fixture("stepfun/rate_limit.json")}))
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        urls = [r["url"].rsplit("/", 1)[-1] for r in self.transport.requests]
        self.assertEqual(urls, ["platform.stepfun.com", "RegisterDevice", "SignInByPassword",
                                "QueryStepPlanRateLimit", "GetStepPlanStatus"])
        sign_in = self.transport.requests[2]
        self.assertEqual(json.loads(sign_in["body"]), {"username": "user@example.test", "password": "pw-secret"})
        self.assertIn("INGRESSCOOKIE=ingress-fixture", sign_in["headers"]["Cookie"])
        self.assertIn("Oasis-Token=anon-access...anon-refresh", sign_in["headers"]["Cookie"])
        self.assertIn("login-access...login-refresh", self.transport.requests[3]["headers"]["Cookie"])
        self.assertNoSecrets(record, "pw-secret", "login-access")

    def test_rejected_password(self):
        ctx = self.context(env={"STEPFUN_USERNAME": "u", "STEPFUN_PASSWORD": "bad"},
                           routes=login_routes(**{PASSPORT + "SignInByPassword": (401, {"message": "bad"})}))
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_missing_ingress_cookie(self):
        ctx = self.context(config={"username": "u", "password": "p"}, routes=login_routes(**{LANDING: "<html/>"}))
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("ingress", record["detail"])

    def test_rejected_token_is_refreshed_in_memory(self):
        calls = []

        def rate(method, url, headers, body, timeout):
            calls.append(headers["Cookie"])
            return (401, {"error": "unauthorized"}) if len(calls) == 1 else fixture("stepfun/rate_limit.json")

        ctx = self.context(config={"token": "old-access...old-refresh"},
                           routes={STATUS: {}, PASSPORT + "RefreshToken": pair("new-access", "new-refresh")})
        self.route_callable(RATE, rate)
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertIn("new-access...new-refresh", calls[1])
        refresh = next(r for r in self.transport.requests if r["url"].endswith("RefreshToken"))
        self.assertEqual(refresh["headers"]["Oasis-Token"], "old-access...old-refresh")

    def test_rejected_env_token_falls_back_to_env_sign_in(self):
        calls = []

        def rate(method, url, headers, body, timeout):
            calls.append(headers["Cookie"])
            if "login-access" in headers["Cookie"]:
                return fixture("stepfun/rate_limit.json")
            return {"status": 0, "message": "Unauthorized"}

        ctx = self.context(env={"STEPFUN_TOKEN": "env-access...env-refresh", "STEPFUN_USERNAME": "u",
                                "STEPFUN_PASSWORD": "p"},
                           routes=login_routes(**{PASSPORT + "RefreshToken": (401, {})}))
        self.route_callable(RATE, rate)
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertIn("env-access...env-refresh", calls[0])
        self.assertEqual(len(calls), 2)

    def test_rejected_token_without_password(self):
        ctx = self.context(config={"token": "tok"}, routes={RATE: (401, {}), PASSPORT + "RefreshToken": (401, {})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("Oasis-Token", record["detail"])

    def test_api_error_status(self):
        ctx = self.context(config={"token": "tok"}, routes={RATE: {"status": 0, "message": "plan not found"}})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("plan not found", record["detail"])

    def test_missing_rate_fields(self):
        ctx = self.context(config={"token": "tok"}, routes={RATE: {"status": 1}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejects_ctl_or_semicolon_in_token(self):
        for bad in ("tok\r\nX-Injected: 1", "tok; evil=1"):
            ctx = self.context(config={"token": bad})
            self.assertIsNone(self.fetch(ctx))
            self.assertEqual(self.transport.requests, [])

    # -- helpers ------------------------------------------------------------

    def route_callable(self, key, handler):
        """Answer one route from a function of the request, for multi-step flows."""
        fake = self.transport

        def call(method, url, headers, body, timeout):
            if f"{method} {url}" == key:
                fake.routes[key] = handler(method, url, headers, body, timeout)
            return fake(method, url, headers, body, timeout)

        self.current_ctx._transport = call

    def context(self, **kwargs):
        ctx = super().context(**kwargs)
        self.current_ctx = ctx
        return ctx


if __name__ == "__main__":
    unittest.main()
