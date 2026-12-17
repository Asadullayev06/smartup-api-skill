"""Typed domain-module wrappers and read/write coverage matrix for SmartUp SDK."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from smartup.models import OperationRisk
from smartup.read_verifier import classify_org_scope_model
from smartup.sdk.contracts_typed import ContractValidationMode
from smartup.sdk.pipeline import ReadResult, WritePreparation
from smartup.sdk.registry import OperationRegistry

if TYPE_CHECKING:
    from smartup.sdk.client import AsyncSmartUpClient, SmartUpClient


@dataclass(frozen=True)
class _SyncModuleBase:
    _client: SmartUpClient

    def _read(
        self,
        op_id: str,
        payload: dict[str, Any] | None = None,
        *,
        max_pages: int = 5,
        page_size: int | None = None,
        extra_headers: dict[str, str] | None = None,
        validation_mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
    ) -> ReadResult:
        return self._client.execute_read(
            op_id,
            payload=payload if payload is not None else {},
            max_pages=max_pages,
            page_size=page_size,
            extra_headers=extra_headers,
            validation_mode=validation_mode,
        )

    def _iter_rows(
        self,
        op_id: str,
        payload: dict[str, Any] | None = None,
        *,
        max_pages: int = 10,
        page_size: int | None = None,
        require_complete: bool = False,
    ) -> Iterator[dict[str, Any]]:
        return self._client.iter_read_rows(
            op_id,
            payload=payload if payload is not None else {},
            max_pages=max_pages,
            page_size=page_size,
            require_complete=require_complete,
        )

    def _prepare(
        self, op_id: str, payload: dict[str, Any] | list[Any], *, actor: str = "sdk-operator"
    ) -> WritePreparation:
        return self._client.prepare_write(op_id, payload=payload, actor=actor)


@dataclass(frozen=True)
class _AsyncModuleBase:
    _client: AsyncSmartUpClient

    async def _read(
        self,
        op_id: str,
        payload: dict[str, Any] | None = None,
        *,
        max_pages: int = 5,
        page_size: int | None = None,
        extra_headers: dict[str, str] | None = None,
        validation_mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
    ) -> ReadResult:
        return await self._client.execute_read(
            op_id,
            payload=payload if payload is not None else {},
            max_pages=max_pages,
            page_size=page_size,
            extra_headers=extra_headers,
            validation_mode=validation_mode,
        )

    def _iter_rows(
        self,
        op_id: str,
        payload: dict[str, Any] | None = None,
        *,
        max_pages: int = 10,
        page_size: int | None = None,
        require_complete: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        return self._client.iter_read_rows(
            op_id,
            payload=payload if payload is not None else {},
            max_pages=max_pages,
            page_size=page_size,
            require_complete=require_complete,
        )

    def _prepare(
        self, op_id: str, payload: dict[str, Any] | list[Any], *, actor: str = "sdk-operator"
    ) -> WritePreparation:
        return self._client.prepare_write(op_id, payload=payload, actor=actor)


class ProductsModule(_SyncModuleBase):
    """Typed wrappers for SmartUp product catalog, groups, producers, and services."""

    def list_products(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("v2_inventory_list", payload, **kw)

    def iter_products(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> Iterator[dict[str, Any]]:
        return self._iter_rows("v2_inventory_list", payload, **kw)

    def export_products(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("inventory", payload, **kw)

    def list_product_groups(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("v2_product_group_list", payload, **kw)

    def export_product_groups(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("product_group", payload, **kw)

    def list_product_types(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("v2_product_type_list", payload, **kw)

    def export_producers(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("producer", payload, **kw)

    def export_services(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("service_export", payload, **kw)

    def prepare_inventory_import(
        self, payload: dict[str, Any], *, actor: str = "sdk-operator"
    ) -> WritePreparation:
        return self._prepare("inventory_import", payload, actor=actor)


class PricesModule(_SyncModuleBase):
    """Typed wrappers for price types, product prices, and promotional actions."""

    def export_price_types(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("price_type", payload, **kw)

    def export_product_prices(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return self._read("product_price", payload, **kw)

    def export_actions(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("v2_action_export", payload, **kw)


class WarehousesModule(_SyncModuleBase):
    """Typed wrappers for warehouses, stock balances, movements, stocktaking, and write-offs."""

    def export_warehouses(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("warehouse_export", payload, **kw)

    def export_balances(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return self._read("balance", payload, **kw)

    def export_currency_balances(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return self._read("inventory_balance_export_by_currency", payload, **kw)

    def export_v2_balances(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return self._read("v2_inventory_balance_export", payload, **kw)

    def export_stocktaking(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("stocktaking_export", payload, **kw)

    def export_write_offs(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("write_off_export", payload, **kw)

    def export_internal_movements(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return self._read("internal_movement_export", payload, **kw)


class CustomersModule(_SyncModuleBase):
    """Typed wrappers for legal persons, natural persons, person groups/types, and contracts."""

    def list_legal_persons(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("v2_legal_person_list", payload, **kw)

    def export_legal_persons(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("legal_person", payload, **kw)

    def list_natural_persons(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("v2_natural_person_list", payload, **kw)

    def export_natural_persons(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return self._read("natural_person", payload, **kw)

    def list_person_groups(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("v2_person_group_list", payload, **kw)

    def list_person_types(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("v2_person_type_list", payload, **kw)

    def export_contracts(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("contract", payload, **kw)


class SalesModule(_SyncModuleBase):
    """Typed wrappers for sales orders, order line items, returns, visits, and imports."""

    def list_orders(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("v2_order_list", payload, **kw)

    def iter_orders(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> Iterator[dict[str, Any]]:
        return self._iter_rows("v2_order_list", payload, **kw)

    def list_order_products(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return self._read("v2_order_products_list", payload, **kw)

    def export_orders(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return self._read("order_export", payload, **kw)

    def export_orders_v3(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("v2_order_v3_export", payload, **kw)

    def export_returns(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("return_export", payload, **kw)

    def export_visits(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("visit_export", payload, **kw)

    def export_aggregated_visits(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return self._read("visit_aggregated_export", payload, **kw)

    def prepare_order_import(
        self, payload: dict[str, Any], *, actor: str = "sdk-operator"
    ) -> WritePreparation:
        return self._prepare("order_import", payload, actor=actor)

    def prepare_return_import(
        self, payload: dict[str, Any], *, actor: str = "sdk-operator"
    ) -> WritePreparation:
        return self._prepare("return_import", payload, actor=actor)


class FinanceModule(_SyncModuleBase):
    """Typed wrappers for customer payments, cash/bank statements, and reconciliation acts."""

    def export_cashins(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("cashin", payload, **kw)

    def export_cash_operations(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return self._read("cash_operations_export", payload, **kw)

    def export_bank_statements(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return self._read("bank_statements_export", payload, **kw)

    def export_reconciliation_act(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return self._read("v2_reconciliation_act_export", payload, **kw)

    def prepare_cashin_import(
        self, payload: dict[str, Any], *, actor: str = "sdk-operator"
    ) -> WritePreparation:
        return self._prepare("cashin_import", payload, actor=actor)


class LogisticsModule(_SyncModuleBase):
    """Typed wrappers for delivery trips and dispatch logistics."""

    def export_logistics(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("logistics", payload, **kw)


class ReferencesModule(_SyncModuleBase):
    """Typed wrappers for sales rooms, agent robots, and return reasons."""

    def export_rooms(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("room", payload, **kw)

    def export_robots(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("robot_export", payload, **kw)

    def export_return_reasons(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("return_reason_export", payload, **kw)


class MerchandisingModule(_SyncModuleBase):
    """Typed wrappers for retail merchandising exports."""

    def export_displays(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("displays_export", payload, **kw)

    def export_planned_visits(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("planned_visits_export", payload, **kw)

    def export_planograms(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("planograms_export", payload, **kw)

    def export_price_tags(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("price_tags_export", payload, **kw)

    def export_shelf_shares(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return self._read("shelf_shares_export", payload, **kw)


class AsyncProductsModule(_AsyncModuleBase):
    """Async typed wrappers mirroring ProductsModule."""

    async def list_products(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return await self._read("v2_inventory_list", payload, **kw)

    def iter_products(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> AsyncIterator[dict[str, Any]]:
        return self._iter_rows("v2_inventory_list", payload, **kw)

    async def export_products(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return await self._read("inventory", payload, **kw)

    async def list_product_groups(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("v2_product_group_list", payload, **kw)

    async def export_product_groups(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("product_group", payload, **kw)

    async def list_product_types(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("v2_product_type_list", payload, **kw)

    async def export_producers(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("producer", payload, **kw)

    async def export_services(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return await self._read("service_export", payload, **kw)

    def prepare_inventory_import(
        self, payload: dict[str, Any], *, actor: str = "sdk-operator"
    ) -> WritePreparation:
        return self._prepare("inventory_import", payload, actor=actor)


class AsyncPricesModule(_AsyncModuleBase):
    """Async typed wrappers mirroring PricesModule."""

    async def export_price_types(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("price_type", payload, **kw)

    async def export_product_prices(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return await self._read("product_price", payload, **kw)

    async def export_actions(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return await self._read("v2_action_export", payload, **kw)


class AsyncWarehousesModule(_AsyncModuleBase):
    """Async typed wrappers mirroring WarehousesModule."""

    async def export_warehouses(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("warehouse_export", payload, **kw)

    async def export_balances(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return await self._read("balance", payload, **kw)

    async def export_currency_balances(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return await self._read("inventory_balance_export_by_currency", payload, **kw)

    async def export_v2_balances(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return await self._read("v2_inventory_balance_export", payload, **kw)

    async def export_stocktaking(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("stocktaking_export", payload, **kw)

    async def export_write_offs(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("write_off_export", payload, **kw)

    async def export_internal_movements(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("internal_movement_export", payload, **kw)


class AsyncCustomersModule(_AsyncModuleBase):
    """Async typed wrappers mirroring CustomersModule."""

    async def list_legal_persons(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("v2_legal_person_list", payload, **kw)

    async def export_legal_persons(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("legal_person", payload, **kw)

    async def list_natural_persons(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("v2_natural_person_list", payload, **kw)

    async def export_natural_persons(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("natural_person", payload, **kw)

    async def list_person_groups(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("v2_person_group_list", payload, **kw)

    async def list_person_types(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("v2_person_type_list", payload, **kw)

    async def export_contracts(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("contract", payload, **kw)


class AsyncSalesModule(_AsyncModuleBase):
    """Async typed wrappers mirroring SalesModule."""

    async def list_orders(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return await self._read("v2_order_list", payload, **kw)

    def iter_orders(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> AsyncIterator[dict[str, Any]]:
        return self._iter_rows("v2_order_list", payload, **kw)

    async def list_order_products(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return await self._read("v2_order_products_list", payload, **kw)

    async def export_orders(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return await self._read("order_export", payload, **kw)

    async def export_orders_v3(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("v2_order_v3_export", payload, **kw)

    async def export_returns(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return await self._read("return_export", payload, **kw)

    async def export_visits(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return await self._read("visit_export", payload, **kw)

    async def export_aggregated_visits(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return await self._read("visit_aggregated_export", payload, **kw)

    def prepare_order_import(
        self, payload: dict[str, Any], *, actor: str = "sdk-operator"
    ) -> WritePreparation:
        return self._prepare("order_import", payload, actor=actor)

    def prepare_return_import(
        self, payload: dict[str, Any], *, actor: str = "sdk-operator"
    ) -> WritePreparation:
        return self._prepare("return_import", payload, actor=actor)


class AsyncFinanceModule(_AsyncModuleBase):
    """Async typed wrappers mirroring FinanceModule."""

    async def export_cashins(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return await self._read("cashin", payload, **kw)

    async def export_cash_operations(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("cash_operations_export", payload, **kw)

    async def export_bank_statements(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("bank_statements_export", payload, **kw)

    async def export_reconciliation_act(self, payload: dict[str, Any], **kw: Any) -> ReadResult:
        return await self._read("v2_reconciliation_act_export", payload, **kw)

    def prepare_cashin_import(
        self, payload: dict[str, Any], *, actor: str = "sdk-operator"
    ) -> WritePreparation:
        return self._prepare("cashin_import", payload, actor=actor)


class AsyncLogisticsModule(_AsyncModuleBase):
    """Async typed wrappers mirroring LogisticsModule."""

    async def export_logistics(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("logistics", payload, **kw)


class AsyncReferencesModule(_AsyncModuleBase):
    """Async typed wrappers mirroring ReferencesModule."""

    async def export_rooms(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return await self._read("room", payload, **kw)

    async def export_robots(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return await self._read("robot_export", payload, **kw)

    async def export_return_reasons(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("return_reason_export", payload, **kw)


class AsyncMerchandisingModule(_AsyncModuleBase):
    """Async typed wrappers mirroring MerchandisingModule."""

    async def export_displays(self, payload: dict[str, Any] | None = None, **kw: Any) -> ReadResult:
        return await self._read("displays_export", payload, **kw)

    async def export_planned_visits(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("planned_visits_export", payload, **kw)

    async def export_planograms(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("planograms_export", payload, **kw)

    async def export_price_tags(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("price_tags_export", payload, **kw)

    async def export_shelf_shares(
        self, payload: dict[str, Any] | None = None, **kw: Any
    ) -> ReadResult:
        return await self._read("shelf_shares_export", payload, **kw)


_TYPED_READ_WRAPPERS: dict[str, str] = {
    "v2_inventory_list": "products.list_products",
    "inventory": "products.export_products",
    "v2_product_group_list": "products.list_product_groups",
    "product_group": "products.export_product_groups",
    "v2_product_type_list": "products.list_product_types",
    "producer": "products.export_producers",
    "service_export": "products.export_services",
    "price_type": "prices.export_price_types",
    "product_price": "prices.export_product_prices",
    "v2_action_export": "prices.export_actions",
    "warehouse_export": "warehouses.export_warehouses",
    "balance": "warehouses.export_balances",
    "inventory_balance_export_by_currency": "warehouses.export_currency_balances",
    "v2_inventory_balance_export": "warehouses.export_v2_balances",
    "stocktaking_export": "warehouses.export_stocktaking",
    "write_off_export": "warehouses.export_write_offs",
    "internal_movement_export": "warehouses.export_internal_movements",
    "v2_legal_person_list": "customers.list_legal_persons",
    "legal_person": "customers.export_legal_persons",
    "v2_natural_person_list": "customers.list_natural_persons",
    "natural_person": "customers.export_natural_persons",
    "v2_person_group_list": "customers.list_person_groups",
    "v2_person_type_list": "customers.list_person_types",
    "contract": "customers.export_contracts",
    "v2_order_list": "sales.list_orders",
    "v2_order_products_list": "sales.list_order_products",
    "order_export": "sales.export_orders",
    "v2_order_v3_export": "sales.export_orders_v3",
    "return_export": "sales.export_returns",
    "visit_export": "sales.export_visits",
    "visit_aggregated_export": "sales.export_aggregated_visits",
    "cashin": "finance.export_cashins",
    "cash_operations_export": "finance.export_cash_operations",
    "bank_statements_export": "finance.export_bank_statements",
    "v2_reconciliation_act_export": "finance.export_reconciliation_act",
    "logistics": "logistics.export_logistics",
    "room": "references.export_rooms",
    "robot_export": "references.export_robots",
    "return_reason_export": "references.export_return_reasons",
    "displays_export": "merchandising.export_displays",
    "planned_visits_export": "merchandising.export_planned_visits",
    "planograms_export": "merchandising.export_planograms",
    "price_tags_export": "merchandising.export_price_tags",
    "shelf_shares_export": "merchandising.export_shelf_shares",
}


def build_sdk_coverage_matrix(registry: OperationRegistry) -> dict[str, Any]:
    """Generate machine-readable SDK coverage matrix across all 54 reads & 43 mutations."""
    reads: list[dict[str, Any]] = []
    writes: list[dict[str, Any]] = []
    for op in sorted(registry.list_operations(include_unsupported=False), key=lambda o: o.id):
        req_h, resp_h, _ = registry.contract_hashes(op.id)
        entry = {
            "operation_id": op.id,
            "module": op.module,
            "risk": op.risk.value,
            "api_version": op.api_version.value,
            "generic_interface": (
                "execute_read" if op.risk == OperationRisk.READ else "prepare_write"
            ),
            "typed_wrapper": _TYPED_READ_WRAPPERS.get(op.id),
            "request_model_available": True,
            "response_model_available": len(op.response_schema.fields) > 0,
            "pagination_strategy": op.pagination.mode,
            "org_scope_model": classify_org_scope_model(op).value,
            "synthetic_fixture_available": (
                op.synthetic_request_example is not None
                and op.synthetic_response_example is not None
            ),
            "request_schema_hash": req_h,
            "response_schema_hash": resp_h,
            "live_verified": op.live_verified,
            "enabled": op.enabled,
            "limitations": op.limitations,
        }
        if op.risk == OperationRisk.READ:
            reads.append(entry)
        else:
            writes.append(entry)

    return {
        "documented_operations": len(reads) + len(writes),
        "read_operations": len(reads),
        "write_and_destructive_operations": len(writes),
        "typed_read_wrappers": len(_TYPED_READ_WRAPPERS),
        "reads": reads,
        "writes": writes,
    }
