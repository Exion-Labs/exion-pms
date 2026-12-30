"""Verify that kamra_managed_updates=1 blocks all outbound Kamra services."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from kamra import apps, health, localization, marketplace, public_api, telemetry
from kamra.connect import client as connect_client
from kamra.upstream import upstream_blocked


def _fail_network(*args, **kwargs):
	raise AssertionError(f"Outbound network call attempted while upstream_blocked: {args} {kwargs}")


class TestUpstreamBlocked(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self._prev_managed = frappe.conf.get("kamra_managed_updates")
		self._prev_telemetry = frappe.conf.get("kamra_telemetry")
		self._prev_verify = frappe.conf.get("kamra_verify_enabled")
		frappe.conf["kamra_managed_updates"] = 1

	def tearDown(self):
		for key, prev in (
			("kamra_managed_updates", self._prev_managed),
			("kamra_telemetry", self._prev_telemetry),
			("kamra_verify_enabled", self._prev_verify),
		):
			if prev is None:
				frappe.conf.pop(key, None)
			else:
				frappe.conf[key] = prev
		super().tearDown()

	def test_helper_and_site_info(self):
		self.assertTrue(upstream_blocked())
		self.assertTrue(public_api.site_info().get("upstream_blocked"))

	def test_health_and_release_poll_make_no_request(self):
		with patch.object(health, "urlopen", side_effect=_fail_network):
			health.poll_github_releases()
			res = health.system_health(refresh=1)
		self.assertTrue(res["managed_updates"])
		self.assertEqual(res["latest"], {
			"ok": False,
			"error": "managed",
			"tag": None,
			"name": None,
			"url": None,
			"published_at": None,
		})
		version_check = next(c for c in res["checks"] if c["id"] == "version")
		self.assertIsNone(version_check["link"])
		self.assertIsNone(res["upgrade"]["docs"])
		self.assertIsNone(res["upgrade"]["releases"])

	def test_telemetry_and_registration_blocked_without_config_key(self):
		frappe.conf.pop("kamra_telemetry", None)
		self.assertTrue(telemetry.disabled_by_config())
		self.assertFalse(telemetry.enabled())
		with patch("requests.post", side_effect=_fail_network), patch(
			"requests.request", side_effect=_fail_network
		):
			self.assertFalse(telemetry.send_heartbeat())
			with self.assertRaises(frappe.ValidationError):
				telemetry.save_registration("Test Hotel", "owner@example.com")
			with self.assertRaises(frappe.ValidationError):
				telemetry.remove_registration()

	def test_marketplace_blocked_and_no_record_created(self):
		prop = frappe.get_all("Property", pluck="name", limit=1)
		if not prop:
			self.skipTest("No Property in test site")
		prop_name = prop[0]
		before = frappe.db.count("Integration Request")
		self.assertFalse(marketplace.sending_on())
		with patch("requests.post", side_effect=_fail_network):
			marketplace.sync_requests()
			cats = marketplace.registry(prop_name)
			with self.assertRaises(frappe.ValidationError):
				marketplace.request_integration(prop_name, "Blocked Integration")
			with self.assertRaises(frappe.ValidationError):
				marketplace.enterprise_enquiry(prop_name, "Kamra Enterprise")
			with self.assertRaises(frappe.ValidationError):
				marketplace.set_request_sending(1)
		self.assertEqual(frappe.db.count("Integration Request"), before)
		cat_names = {c["category"] for c in cats}
		self.assertNotIn("Kamra Enterprise", cat_names)
		self.assertNotIn("Build for Kamra", cat_names)
		apps_cat = next(c for c in cats if c["category"] == "Kamra apps")
		self.assertNotIn("Kamra Cloud", apps_cat["blurb"])
		for cat in cats:
			for card in cat["cards"]:
				self.assertNotEqual(card["kind"], "link")
				self.assertNotEqual(card["kind"], "request")

	def test_catalog_returns_empty_without_network(self):
		with patch("requests.get", side_effect=_fail_network):
			self.assertEqual(apps.catalog(), [])

	def test_connect_refused_for_default_custom_and_existing_key(self):
		with patch("requests.post", side_effect=_fail_network):
			with self.assertRaises(frappe.ValidationError):
				connect_client.call("hello", key="k-test")
			s = frappe._dict(hub_url="https://custom.example.com", linked=1)
			with self.assertRaises(frappe.ValidationError):
				connect_client.call("hello", s, key="k-existing")

	def test_verify_stays_off_even_when_enabled_in_conf(self):
		frappe.conf["kamra_verify_enabled"] = 1
		self.assertFalse(localization.verify_released())
