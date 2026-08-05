"""Nạp và index 9 CSV Olist một lần duy nhất, tra cứu theo order_id.

Index này cũng là nguồn chân lý để SubmissionGate kiểm tra mọi evidence ID có
thật sự tồn tại trong CSV hay không (chống false-positive evidence, 15% rubric).
"""
import csv
import os

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


class OlistIndex:
    def __init__(self, data_dir=DATA_DIR):
        self.data_dir = data_dir
        self.orders = {}          # order_id -> row
        self.items = {}           # order_id -> [row] (sorted by order_item_id numeric)
        self.payments = {}        # order_id -> [row] (sorted by payment_sequential numeric)
        self.sellers = set()      # seller_id
        self.customers = {}       # customer_id -> row
        self._load()

    def _read(self, name):
        path = os.path.join(self.data_dir, name)
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                yield row

    def _load(self):
        for r in self._read("olist_orders_dataset.csv"):
            self.orders[r["order_id"]] = r

        tmp_items = {}
        for r in self._read("olist_order_items_dataset.csv"):
            tmp_items.setdefault(r["order_id"], []).append(r)
        # DECISION: sắp theo order_item_id TĂNG DẦN theo SỐ HỌC, không theo thứ tự dòng CSV
        for oid, rows in tmp_items.items():
            self.items[oid] = sorted(rows, key=lambda x: int(x["order_item_id"]))

        tmp_pay = {}
        for r in self._read("olist_order_payments_dataset.csv"):
            tmp_pay.setdefault(r["order_id"], []).append(r)
        # DECISION: sắp theo payment_sequential TĂNG DẦN theo SỐ HỌC.
        # Nhiều order có row sequential 2 đứng TRƯỚC 1 trong file CSV.
        for oid, rows in tmp_pay.items():
            self.payments[oid] = sorted(rows, key=lambda x: int(x["payment_sequential"]))

        for r in self._read("olist_sellers_dataset.csv"):
            self.sellers.add(r["seller_id"])

        for r in self._read("olist_customers_dataset.csv"):
            self.customers[r["customer_id"]] = r

    # --- tra cứu ------------------------------------------------------------
    def order(self, oid):
        return self.orders.get(oid)

    def order_items(self, oid):
        return self.items.get(oid, [])

    def order_payments(self, oid):
        return self.payments.get(oid, [])

    # --- kiểm chứng evidence ID (SubmissionGate dùng) ------------------------
    def has_order(self, oid):
        return oid in self.orders

    def has_item(self, oid, item_no):
        return any(i["order_item_id"] == str(item_no) for i in self.order_items(oid))

    def has_payment(self, oid, seq):
        return any(p["payment_sequential"] == str(seq) for p in self.order_payments(oid))

    def has_seller(self, sid):
        return sid in self.sellers
