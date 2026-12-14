# SmartUp API Skill — Документация (Русский раздел)

> [!NOTE]
> Портал мультиязычной структуры документации (`mkdocs.yml` / `docs/i18n/`). Основная техническая спецификация поддерживается в [английском разделе](../en/user-guide/README.md), а ключевые инструменты поиска и оценки полностью работают на русском языке.

## Доступные возможности на русском языке

- **Поиск операций API на русском языке:**

```bash
python skills/smartup-api/scripts/search_api.py --query "остаток склад" --risk read
python skills/smartup-api/scripts/search_api.py --query "заказ договор возврат"
```

- **Основные модули (краткий глоссарий):**
  - **Заказы (`order_export`, `v2_order_list`):** учёт сделок, лимит 30 дней по умолчанию, изоляция по `filial_id`.
  - **Товары и остатки (`v2_inventory_list`, `balance`, `warehouse_export`):** числовые поля в `Decimal`, коды и ID с ведущими нулями в виде строк (`"001"`).
  - **Цены и акции (`price_type`, `product_price`, `v2_action_export`):** `product_price` возвращает ключ `inventory[]`.
  - **Финансы и сверка (`cashin`, `v2_reconciliation_act_export`):** сверка задолженности, формат ISO в `reconciliation_acts:export`.
- **Безопасность и статус (`v0.4.0-alpha`):** все сетевые запросы на запись отключены; живое тестирование приостановлено (`ORG-INC-FD98750B16B3`).
