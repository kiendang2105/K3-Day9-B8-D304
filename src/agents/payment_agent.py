"""
Payment Agent
Domain: Payment reconciliation
"""
from typing import List
from src.models.schemas import PaymentData, PaymentRecord, AgentState
from src.utils.data_loader import DataLoader
from src.utils.logger import TraceLogger
from src.config.constants import PAYMENT_TOLERANCE_BRL


class PaymentAgent:
    """Agent responsible for payment analysis and reconciliation"""
    
    def __init__(self, data_loader: DataLoader, trace_logger: TraceLogger):
        self.data_loader = data_loader
        self.trace_logger = trace_logger
    
    def investigate(self, state: AgentState) -> AgentState:
        """
        Investigate payment records and reconcile with order total
        
        Returns:
            Updated state with payment_data populated
        """
        case_id = state.case_id
        order_id = state.order_id
        
        if state.order_data is None:
            state.errors.append("Payment agent called before order data available")
            return state
        
        self.trace_logger.log(
            case_id=case_id,
            agent="payment",
            action="start_investigation",
            order_id=order_id
        )
        
        # Get payments
        payments_df = self.data_loader.get_order_payments(order_id)
        
        payments = []
        payment_total = 0.0
        
        for _, payment_row in payments_df.iterrows():
            payment = PaymentRecord(
                payment_sequential=int(payment_row['payment_sequential']),
                payment_type=str(payment_row['payment_type']),
                payment_installments=int(payment_row['payment_installments']),
                payment_value=float(payment_row['payment_value'])
            )
            payments.append(payment)
            payment_total += payment.payment_value
        
        payment_total = round(payment_total, 2)
        payment_count = len(payments)
        is_split_payment = payment_count >= 2
        
        # Reconcile with order total
        order_total = state.order_data.item_total_brl + state.order_data.freight_total_brl
        difference = abs(payment_total - order_total)
        payment_matches_order = difference <= PAYMENT_TOLERANCE_BRL
        
        payment_data = PaymentData(
            order_id=order_id,
            payments=payments,
            payment_total_brl=payment_total,
            payment_count=payment_count,
            is_split_payment=is_split_payment,
            payment_matches_order=payment_matches_order,
            difference_brl=round(difference, 2)
        )
        
        self.trace_logger.log(
            case_id=case_id,
            agent="payment",
            action="investigation_complete",
            payment_count=payment_count,
            payment_total=payment_total,
            is_split=is_split_payment,
            matches_order=payment_matches_order,
            difference=difference
        )
        
        state.payment_data = payment_data
        return state
