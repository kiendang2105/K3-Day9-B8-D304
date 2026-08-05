"""
Data loading and caching utilities
"""
import pandas as pd
import os
from typing import Dict, Optional
from src.config.constants import *


class DataLoader:
    """Singleton class to load and cache CSV data"""
    
    _instance = None
    _cache: Dict[str, pd.DataFrame] = {}
    _indices: Dict[str, Dict] = {}
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(DataLoader, cls).__new__(cls)
        return cls._instance
    
    def __init__(self):
        if not self._cache:
            self._load_all_data()
            self._build_indices()
    
    def _load_all_data(self):
        """Load all CSV files into memory"""
        print("Loading CSV data...")
        
        self._cache['orders'] = pd.read_csv(os.path.join(DATA_DIR, ORDERS_FILE))
        self._cache['items'] = pd.read_csv(os.path.join(DATA_DIR, ITEMS_FILE))
        self._cache['payments'] = pd.read_csv(os.path.join(DATA_DIR, PAYMENTS_FILE))
        self._cache['customers'] = pd.read_csv(os.path.join(DATA_DIR, CUSTOMERS_FILE))
        self._cache['sellers'] = pd.read_csv(os.path.join(DATA_DIR, SELLERS_FILE))
        self._cache['products'] = pd.read_csv(os.path.join(DATA_DIR, PRODUCTS_FILE))
        self._cache['reviews'] = pd.read_csv(os.path.join(DATA_DIR, REVIEWS_FILE))
        self._cache['geolocation'] = pd.read_csv(os.path.join(DATA_DIR, GEOLOCATION_FILE))
        self._cache['translation'] = pd.read_csv(os.path.join(DATA_DIR, TRANSLATION_FILE))
        
        print(f"Loaded {len(self._cache)} CSV files")
        print(f"- Orders: {len(self._cache['orders'])} rows")
        print(f"- Items: {len(self._cache['items'])} rows")
        print(f"- Payments: {len(self._cache['payments'])} rows")
    
    def _build_indices(self):
        """Build lookup indices for O(1) access"""
        print("Building indices...")
        
        # Order index
        self._indices['orders'] = {
            row['order_id']: idx 
            for idx, row in self._cache['orders'].iterrows()
        }
        
        # Customer index
        self._indices['customers'] = {
            row['customer_id']: idx 
            for idx, row in self._cache['customers'].iterrows()
        }
        
        # Seller index
        self._indices['sellers'] = {
            row['seller_id']: idx 
            for idx, row in self._cache['sellers'].iterrows()
        }
        
        print(f"Built {len(self._indices)} indices")
    
    def get_order(self, order_id: str) -> Optional[pd.Series]:
        """Get order by ID"""
        idx = self._indices['orders'].get(order_id)
        if idx is None:
            return None
        return self._cache['orders'].iloc[idx]
    
    def get_order_items(self, order_id: str) -> pd.DataFrame:
        """Get all items for an order"""
        return self._cache['items'][self._cache['items']['order_id'] == order_id]
    
    def get_order_payments(self, order_id: str) -> pd.DataFrame:
        """Get all payments for an order"""
        return self._cache['payments'][self._cache['payments']['order_id'] == order_id]
    
    def get_customer(self, customer_id: str) -> Optional[pd.Series]:
        """Get customer by ID"""
        idx = self._indices['customers'].get(customer_id)
        if idx is None:
            return None
        return self._cache['customers'].iloc[idx]
    
    def get_seller(self, seller_id: str) -> Optional[pd.Series]:
        """Get seller by ID"""
        idx = self._indices['sellers'].get(seller_id)
        if idx is None:
            return None
        return self._cache['sellers'].iloc[idx]
    
    def order_exists(self, order_id: str) -> bool:
        """Check if order exists"""
        return order_id in self._indices['orders']
    
    def seller_exists(self, seller_id: str) -> bool:
        """Check if seller exists"""
        return seller_id in self._indices['sellers']
    
    def get_all_orders(self) -> pd.DataFrame:
        """Get full orders dataframe"""
        return self._cache['orders']
    
    def get_all_items(self) -> pd.DataFrame:
        """Get full items dataframe"""
        return self._cache['items']
    
    def get_all_payments(self) -> pd.DataFrame:
        """Get full payments dataframe"""
        return self._cache['payments']
