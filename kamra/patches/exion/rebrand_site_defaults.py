"""Update default Kamra favicon and agent user first name to Exion defaults.

Custom values set by the hotel or administrator are preserved.
"""

import frappe

from kamra.install import AGENT_EMAIL

OLD_FAVICON = "/assets/kamra/kamra-mark.svg"
NEW_FAVICON = "/assets/kamra/exion-mark.svg"


def execute():
	ws = frappe.get_doc("Website Settings")
	if ws.favicon == OLD_FAVICON:
		ws.favicon = NEW_FAVICON
		ws.flags.ignore_permissions = True
		ws.save()

	if frappe.db.exists("User", AGENT_EMAIL):
		first_name = frappe.db.get_value("User", AGENT_EMAIL, "first_name")
		if first_name == "Kamra":
			frappe.db.set_value("User", AGENT_EMAIL, "first_name", "Exion", update_modified=False)
