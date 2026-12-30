<p align="center">
  <img src="frontend/public/exion-mark.svg" width="80" alt="Exion PMS" />
</p>

<h1 align="center">Exion PMS</h1>

<p align="center">
  Hotel property management system by <b>Exion Labs</b> — front desk, direct booking, housekeeping, point of sale, banquets, and billing.
</p>

<p align="center">
  Contact: <a href="mailto:hello@exionlabs.dev">hello@exionlabs.dev</a>
</p>

---

## Attribution

Exion PMS is a modified distribution based on [Kamra PMS](https://github.com/Kamra-PMS/kamra-pms) (licensed under Apache-2.0), originally developed by HeyKoala. Exion PMS and Exion Labs are not affiliated with, certified by, or endorsed by the Kamra PMS project.

See [license.txt](license.txt) and [NOTICE](NOTICE) for licensing details.

## Development

- Backend: Frappe app under `kamra/` (internal package name preserved for compatibility)
- Frontend: React SPA under `frontend/` (`cd frontend && npm run build`)
- Do not commit `kamra/public/frontend/`; CI and releases rebuild it.
