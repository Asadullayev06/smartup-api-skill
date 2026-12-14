# SmartUp Application Knowledge Base

> [!NOTE]
> **Source attribution & confidence:** Content in this guide is compiled from publicly documented SmartUp product pages (`smartup24.com`, SFA/DMS/FIN/B2B Marketplace/POS), Green White Solutions technical documentation (`api.greenwhite.uz`, documentation release `21.09.2026`), and repository API contract audits (`v0.4.0-alpha` target). Where exact UI click sequences or internal company-configured workflows are not publicly specified, this guide states **High / Medium / Documented-Design** confidence explicitly rather than inventing menu screens or undocumented features.

## 1. SmartUp Product Suite & Application Modules

SmartUp (developed by Green White Solutions / Green White) is a trade, distribution, and enterprise ERP ecosystem structured around five integrated product pillars:

| Product / Module | Primary Audience | Core Functional Scope | Primary Linked API Folders | Source Confidence |
| --- | --- | --- | --- | --- |
| **SmartUp SFA** (Sales Force Automation) | Field sales reps, merchandisers, supervisors, van sellers | Outlet visits, pre-selling orders, van-selling receipts, GPS check-in, MML/OSA/OOS audits, planograms, shelf shares, mobile offline queue | `Documents / Sale`, `Merchandising`, `References` | **High** (`smartup24.com/en/platform/sfa/` & API `21.09.2026`) |
| **SmartUp DMS** (Distribution Management) | Distributors, warehouse operators, dispatchers, fleet coordinators | Multi-warehouse stock, purchasing, receipts, internal & cross-org transfers, stocktaking, write-offs, FEFO/batches, trip logistics, cash register binding | `Documents / Warehouse`, `Documents / Logistics`, `Balance`, `Documents / Equipment` | **High** (`smartup24.com` & API `21.09.2026`) |
| **SmartUp FIN** (Finance & Accounting) | Accountants, treasury, credit controllers | Cash-in client payments, offsetting/cancellation, bank statements, cashbook entries, customer debt reconciliation, payroll & manufacturing initial balances | `Documents / Finance`, `Documents / Payroll`, `Documents / Manufacturing`, `API v2 (Sale)` (`reconciliation_acts:export`) | **High** (`smartup24.com` & API `21.09.2026`) |
| **SmartUp B2B Marketplace** | Retail outlets, wholesale suppliers | Digital B2B ordering portal connected into distributor order & stock fulfillment | Reflected downstream via `Documents / Sale` (`order$export` / `v3/tdeal/order$export`) | **Medium** (public suite overview; no dedicated public marketplace REST folder) |
| **SmartUp POS** | Retail point-of-sale cashiers & fiscalization operators | Storefront checkout, fiscal cash-register integration, serialized marking (`DataMatrix`) | Marking & fiscal ops via `Documents / Sale` (`order$attach_marking_codes`), `Documents / Logistics` | **Medium** (public suite overview & fiscal/marking REST operations) |

## 2. How to Use This Guide

- **[Organizations, Master Data, Pricing & Access](org-products-pricing.md)** — `filial`, `subfilial`, `room`, `warehouse`, products/units/kinds, categories, price types, promo actions, legal/natural persons, contracts, employee roles/robots, permissions & security controls.
- **[Orders, Warehouse, Logistics & Merchandising](orders-warehouse-logistics.md)** — Order-to-Cash (O2C) status lifecycle, Procure-to-Pay (P2P) & suppliers, stock movements/disaggregation/stocktaking/write-offs, returns, fleet trips, and field merchandising audits.
- **[Finance, Mobile Sync, Reporting & Error Playbook](finance-mobile-errors.md)** — Customer payments, debt reconciliation acts, mobile offline queue & `REJECT -> OWNER -> FIX -> REPLAY` loop, analytics (`v2` feeds & official MCP), and concrete troubleshooting for application & API errors.

## 3. Confidence & Accuracy Rules

1. **No Invented UI Navigation:** Exact button paths depend on tenant customization, role templates, and SmartUp version; this guide describes business entities, state rules, and verified API parameters rather than guessing screen labels.
2. **All REST Operations Use HTTP `POST`:** SmartUp does not expose HTTP `GET`/`PUT`/`DELETE` resource endpoints in the documented external API (`97` official operations, plus `1` confirmed unsupported candidate `staff_export`).
3. **Read-Only Alpha Posture:** Integration code and verification tools in this repository remain read-only/offline until explicit account-isolation and operator clearance is completed (`ORG-INC-FD98750B16B3`).
