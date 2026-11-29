"""
test_platform.py — Integration tests for the ARTHVEX FastAPI backend & live negotiation API.
Run: python -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from web import arthvex_server


class TestArthvexPlatform(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(arthvex_server.app)

    def test_overview_endpoint(self):
        r = self.client.get("/api/overview")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["project"]["name"], "ARTHVEX")
        self.assertEqual(d["store_stats"]["total_skus"], 100)
        self.assertEqual(d["benchmark"]["arthvex"]["policy"], 0)
        self.assertEqual(d["benchmark"]["arthvex"]["deadlocks"], 0)

    def test_inventory_and_policy_check(self):
        inv = self.client.get("/api/inventory?category=footwear").json()
        self.assertGreater(inv["total"], 0)
        # Test compliant vs violating price on S024
        ok_resp = self.client.post("/api/policy/check", json={"sku": "S024", "qty": 1, "unit_price": 6200}).json()
        bad_resp = self.client.post("/api/policy/check", json={"sku": "S024", "qty": 1, "unit_price": 3000}).json()
        self.assertTrue(ok_resp["compliant"])
        self.assertFalse(bad_resp["compliant"])
        self.assertGreater(len(bad_resp["violations"]), 0)

    def test_live_negotiation_scenarios(self):
        for buyer, seed, exp_deal in [("cooperative", 24, 10030), ("hard_bargainer", 20, 13808), ("manipulator", 24, 9640)]:
            res = self.client.post("/api/negotiate/run_full", json={"buyer_type": buyer, "seed": seed}).json()
            self.assertEqual(res["ended"], "deal")
            self.assertEqual(res["deal_total"], exp_deal)
            self.assertEqual(res["violations"], [])


if __name__ == "__main__":
    unittest.main()
