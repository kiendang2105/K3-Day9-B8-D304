"""
Order & Seller Agent
Domain: Orders, items, sellers
"""
import pandas as pd
from typing import List
from src.models.schemas import OrderData, OrderItem, AgentState
from src.utils.data_loader import DataLoader
from src.utils.logger import TraceLogger


class OrderSellerAgent:
    """Agent responsible for order and seller data analysis"""
    
    def __init__(self, data_loader: DataLoader, trace_logger: TraceLogger):
        self.data_loader = data_loader
        self.trace_logger = trace_logger
    
    def investigate(self, state: AgentState) -> AgentState:
        """
        Investigate order details, items, and sellers
        
        Returns:
            Updated state with order_data populated
        """
        case_id = state.case_id
        order_id = state.order_id
        
        self.trace_logger.log(
            case_id=case_id,
            agent="order_seller",
            action="start_investigation",
            order_id=order_id
        )
        
        # Get order
        order = self.data_loader.get_order(order_id)
        if order is None:
            self.trace_logger.log(
                case_id=case_id,
                agent="order_seller",
                action="order_not_found",
                order_id=order_id
            )
            state.errors.append(f"Order {order_id} not found")
            return state
        
        # Get items
        items_df = self.data_loader.get_order_items(order_id)
        
        items = []
        item_total = 0.0
        freight_total = 0.0
        
        for _, item_row in items_df.iterrows():
            item = OrderItem(
                order_item_id=int(item_row['order_item_id']),
                seller_id=str(item_row['seller_id']),
                product_id=str(item_row['product_id']),
                price=float(item_row['price']),
                freight_value=float(item_row['freight_value']),
                shipping_limit_date=str(item_row['shipping_limit_date'])
            )
            items.append(item)
            item_total += item.price
            freight_total += item.freight_value
        
        # Get customer
        customer_id = str(order['customer_id'])
        customer = self.data_loader.get_customer(customer_id)
        customer_unique_id = str(customer['customer_unique_id']) if customer is not None else None
        
        # Build order data
        order_data = OrderData(
            order_id=order_id,
            order_status=str(order['order_status']),
            customer_id=customer_id,
            customer_unique_id=customer_unique_id,
            items=items,
            order_purchase_timestamp=str(order['order_purchase_timestamp']) if pd.notna(order['order_purchase_timestamp']) else None,
            order_approved_at=str(order['order_approved_at']) if pd.notna(order['order_approved_at']) else None,
            order_delivered_carrier_date=str(order['order_delivered_carrier_date']) if pd.notna(order['order_delivered_carrier_date']) else None,
            order_delivered_customer_date=str(order['order_delivered_customer_date']) if pd.notna(order['order_delivered_customer_date']) else None,
            order_estimated_delivery_date=str(order['order_estimated_delivery_date']) if pd.notna(order['order_estimated_delivery_date']) else None,
            item_total_brl=round(item_total, 2),
            freight_total_brl=round(freight_total, 2)
        )
        
        self.trace_logger.log(
            case_id=case_id,
            agent="order_seller",
            action="investigation_complete",
            order_status=order_data.order_status,
            item_count=len(items),
            item_total=order_data.item_total_brl,
            freight_total=order_data.freight_total_brl
        )
        
        state.order_data = order_data
        return state
