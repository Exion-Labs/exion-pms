"""Single switch for blocking outbound connections to upstream Kamra services.

When site config sets `kamra_managed_updates: 1`, Exion manages the site:
upstream release checks, telemetry/registration, Marketplace requests,
the external app catalog, Kamra Connect, and Kamra Verify are all disabled.
When the key is absent (as in upstream CI), upstream behavior stays unchanged.
"""

from __future__ import annotations

import frappe
from frappe.utils import cint


def upstream_blocked() -> bool:
	"""True when the host manages updates and blocks upstream Kamra services."""
	return bool(cint(frappe.conf.get("kamra_managed_updates")))
