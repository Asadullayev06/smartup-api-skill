# SmartUp API Skill — Hujjatlar (O'zbek tili bo'limi)

> [!NOTE]
> Ko'p tilli hujjatlar tuzilmasi (`mkdocs.yml` / `docs/i18n/`). Asosiy texnik qo'llanmalar [inglizcha bo'limda](../en/user-guide/README.md) yuritiladi; API qidiruv vositasi va AI baholash testlari o'zbek tilidagi so'rovlarni to'liq qo'llab-quvvatlaydi.

## O'zbek tilidagi imkoniyatlar

- **API operatsiyalarini oflayn qidirish:**

```bash
python skills/smartup-api/scripts/search_api.py --query "qoldiq ombor buyurtma" --risk read
python skills/smartup-api/scripts/search_api.py --query "narx mijoz shartnoma"
```

- **Asosiy tushunchalar:**
  - **Buyurtmalar (`order_export`, `v2_order_list`):** 30 kunlik standart sana chegarasi va `filial_id` izolyatsiyasi nazorati.
  - **Mahsulot va ombor qoldig'i (`v2_inventory_list`, `balance`, `warehouse_export`):** narx va miqdorlar `Decimal` bilan hisoblanadi, boshidagi nollarga ega kodlar (`"001"`) matn sifatida saqlanadi.
  - **Narxlar va chegirmalar (`price_type`, `product_price`, `v2_action_export`):** `product_price` javobida `inventory[]` kaliti qaytadi.
  - **Moliya va solishtirma (`cashin`, `v2_reconciliation_act_export`):** qarzdorlik aktlari va to'lovlar nazorati.
- **Xavfsizlik (`v0.4.0-alpha`):** yozish (write) amallari va jonli API testlari vaqtincha to'xtatilgan (`ORG-INC-FD98750B16B3`).
