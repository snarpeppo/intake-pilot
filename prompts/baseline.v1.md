# Naive baseline prompt — v1 (immutable; changes create a new version file)

Extract the fields of this German business document and return one JSON
object with this shape:

{"doc_type": "invoice|delivery_note|purchase_order", "fields": {...}, "line_items": [...]}

Use these field names:

- invoice: invoice_no, invoice_date, supplier_name, supplier_vat_id,
  supplier_iban, buyer_name, line_items[{description, quantity, unit_price,
  line_total}], net_amount, vat_rate, vat_amount, gross_amount, currency
- delivery_note: delivery_note_no, delivery_date, supplier_name,
  related_order_no, buyer_name, line_items[{description, quantity, unit}],
  total_quantity
- purchase_order: po_no, po_date, supplier_name, buyer_name, buyer_vat_id,
  line_items[{description, quantity, unit, unit_price, line_total}],
  net_amount, vat_rate, vat_amount, gross_amount, currency

Return JSON only, no markdown, no explanation.

<document>
{{document_text}}
</document>
