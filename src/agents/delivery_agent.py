"""
Delivery Agent
Domain: Delivery timeline analysis
"""
from datetime import datetime
from typing import Optional
from src.models.schemas import DeliveryAnalysis, AgentState
from src.utils.logger import TraceLogger


class DeliveryAgent:
    """Agent responsible for delivery timeline analysis"""
    
    def __init__(self, trace_logger: TraceLogger):
        self.trace_logger = trace_logger
    
    def _parse_timestamp(self, ts_str: Optional[str]) -> Optional[datetime]:
        """Parse timestamp string to datetime"""
        if ts_str is None or ts_str == 'None':
            return None
        try:
            return datetime.fromisoformat(ts_str.replace('Z', '+00:00'))
        except:
            try:
                # Try another format
                return datetime.strptime(ts_str, '%Y-%m-%d %H:%M:%S')
            except:
                return None
    
    def investigate(self, state: AgentState) -> AgentState:
        """
        Analyze delivery timeline and determine responsibility for late delivery
        
        Returns:
            Updated state with delivery_analysis populated
        """
        case_id = state.case_id
        order_id = state.order_id
        
        if state.order_data is None:
            state.errors.append("Delivery agent called before order data available")
            return state
        
        self.trace_logger.log(
            case_id=case_id,
            agent="delivery",
            action="start_analysis",
            order_id=order_id
        )
        
        order_data = state.order_data
        
        # Parse timestamps
        delivered_customer_date = self._parse_timestamp(order_data.order_delivered_customer_date)
        delivered_carrier_date = self._parse_timestamp(order_data.order_delivered_carrier_date)
        estimated_delivery_date = self._parse_timestamp(order_data.order_estimated_delivery_date)
        
        # Default analysis
        is_late_delivery = False
        late_by_days = None
        seller_handoff_late = False
        responsible_party = None
        responsible_seller_id = None
        
        # Check if delivered late
        if delivered_customer_date and estimated_delivery_date:
            if delivered_customer_date > estimated_delivery_date:
                is_late_delivery = True
                late_by_days = (delivered_customer_date - estimated_delivery_date).days
                
                # Determine responsibility
                # Check if any seller handed off late
                for item in order_data.items:
                    shipping_limit = self._parse_timestamp(item.shipping_limit_date)
                    if shipping_limit and delivered_carrier_date:
                        if delivered_carrier_date > shipping_limit:
                            seller_handoff_late = True
                            responsible_party = "seller"
                            responsible_seller_id = item.seller_id
                            break
                
                # If not seller's fault, it's logistics
                if not seller_handoff_late:
                    responsible_party = "logistics"
        
        delivery_analysis = DeliveryAnalysis(
            order_id=order_id,
            is_late_delivery=is_late_delivery,
            late_by_days=late_by_days,
            seller_handoff_late=seller_handoff_late,
            responsible_party=responsible_party,
            responsible_seller_id=responsible_seller_id
        )
        
        self.trace_logger.log(
            case_id=case_id,
            agent="delivery",
            action="analysis_complete",
            is_late=is_late_delivery,
            late_days=late_by_days,
            responsible=responsible_party,
            seller_fault=seller_handoff_late
        )
        
        state.delivery_analysis = delivery_analysis
        return state
