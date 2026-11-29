from __future__ import annotations

import logging
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

DEXTER_ROOT = Path(__file__).resolve().parents[1]
if str(DEXTER_ROOT) not in sys.path:
    sys.path.insert(0, str(DEXTER_ROOT))

from tenant_scope import resolve_tenant_scope, tenant_blank_state_required


class _ListHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


class TenantScopeMatrixTests(unittest.TestCase):
    def test_proxy_replaces_untrusted_company_headers(self) -> None:
        from tests._dexter_test_harness import load_dexter_module

        module = load_dexter_module()
        upstream = Mock(status_code=200, headers={"Content-Type": "application/json"}, content=b"{}")
        manager = Mock()
        manager.resolve_name.return_value = "ic3"
        manager.is_running.return_value = True
        manager.get_base_url.return_value = "http://127.0.0.1:5001"
        headers = {"X-Dexter-Company-Id": "999", "X-Dexter-Company-Name": "Spoofed"}
        with module.app.test_request_context("/app/ic3/api/test", headers=headers), \
             patch.object(module, "MANAGER", manager), \
             patch.object(module, "_is_proxy_location_scope_violation", return_value=False), \
             patch.object(module, "_effective_company_scope", return_value=7), \
             patch.object(module, "_get_company_by_id", return_value={"name": "Big House Burgers"}), \
             patch.object(module, "_selected_restaurant_record_for_scope", return_value=None), \
             patch.object(module.requests, "request", return_value=upstream) as send:
            module._proxy("ic3", "api/test")
            forwarded = send.call_args.kwargs["headers"]
            self.assertEqual(forwarded["X-Dexter-Company-Id"], "7")
            self.assertEqual(forwarded["X-Dexter-Company-Name"], "Big House Burgers")

        with module.app.test_request_context("/app/ic3/api/test", headers=headers), \
             patch.object(module, "MANAGER", manager), \
             patch.object(module, "_is_proxy_location_scope_violation", return_value=False), \
             patch.object(module, "_effective_company_scope", return_value=None), \
             patch.object(module, "_selected_restaurant_record_for_scope", return_value=None), \
             patch.object(module.requests, "request", return_value=upstream) as send:
            module._proxy("ic3", "api/test")
            forwarded = {key.lower(): value for key, value in send.call_args.kwargs["headers"].items()}
            self.assertNotIn("x-dexter-company-id", forwarded)
            self.assertNotIn("x-dexter-company-name", forwarded)

    def test_header_company_wins_over_session_company(self) -> None:
        scope = resolve_tenant_scope(
            {
                "X-Dexter-Auth": "1",
                "X-Dexter-Company-Name": "Event Mania",
                "X-Dexter-Restaurant-Name": "No Restaurant",
            },
            session_data={"pm_selected_company": "Big House Burgers"},
            company_session_keys=("pm_selected_company",),
        )

        self.assertTrue(scope["is_dexter_proxy"])
        self.assertEqual(scope["company_name"], "Event Mania")
        self.assertEqual(scope["restaurant_name"], "No Restaurant")

    def test_session_company_is_used_when_header_missing(self) -> None:
        scope = resolve_tenant_scope(
            {},
            session_data={"pm_selected_company": "Big House Burgers"},
            company_session_keys=("pm_selected_company",),
        )

        self.assertFalse(scope["is_dexter_proxy"])
        self.assertEqual(scope["company_name"], "Big House Burgers")

    def test_logs_missing_scope_once_per_route(self) -> None:
        logger = logging.getLogger("tenant-scope-test")
        logger.setLevel(logging.WARNING)
        logger.propagate = False
        handler = _ListHandler()
        logger.addHandler(handler)
        try:
            for _ in range(2):
                resolve_tenant_scope(
                    {"X-Dexter-Auth": "1"},
                    app_name="ic3",
                    logger=logger,
                    request_path="/api/dexter/context",
                    method="GET",
                )
        finally:
            logger.removeHandler(handler)

        self.assertEqual(len(handler.messages), 1)
        self.assertIn("missing tenant company scope", handler.messages[0])

    def test_blank_state_matrix_three_companies(self) -> None:
        company_locations = {
            "Big House Burgers": ["Kingsville", "Alice"],
            "Event Mania": [],
            "Future Foods": ["Downtown"],
        }

        for company_name, locations in company_locations.items():
            is_blank = tenant_blank_state_required(company_name, len(locations))
            if company_name == "Event Mania":
                self.assertTrue(is_blank)
            else:
                self.assertFalse(is_blank)


if __name__ == "__main__":
    unittest.main(verbosity=2)
