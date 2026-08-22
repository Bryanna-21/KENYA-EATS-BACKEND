"""
Order lifecycle state machine.

The frontend never sets order status directly to an arbitrary value --
every transition goes through `validate_transition()` below, which
enforces (a) the transition is legal from the current state, and
(b) the caller's role is allowed to perform it.
"""
from .models import OrderStatus, UserRole

ALLOWED_TRANSITIONS = {
    OrderStatus.pending_payment: {OrderStatus.paid, OrderStatus.payment_failed, OrderStatus.cancelled},
    OrderStatus.paid: {OrderStatus.accepted, OrderStatus.rejected, OrderStatus.refunded},
    OrderStatus.accepted: {OrderStatus.preparing, OrderStatus.cancelled},
    OrderStatus.preparing: {OrderStatus.ready_for_pickup, OrderStatus.cancelled},
    OrderStatus.ready_for_pickup: {OrderStatus.rider_assigned, OrderStatus.cancelled},
    OrderStatus.rider_assigned: {OrderStatus.picked_up, OrderStatus.delivery_failed},
    OrderStatus.picked_up: {OrderStatus.in_transit, OrderStatus.delivery_failed},
    OrderStatus.in_transit: {OrderStatus.delivered, OrderStatus.delivery_failed},
    OrderStatus.delivered: set(),
    OrderStatus.cancelled: set(),
    OrderStatus.rejected: set(),
    OrderStatus.delivery_failed: {OrderStatus.refunded},
    OrderStatus.refunded: set(),
    OrderStatus.payment_failed: {OrderStatus.pending_payment},
}

TRANSITION_ROLES = {
    OrderStatus.paid: {"system"},
    OrderStatus.payment_failed: {"system"},
    OrderStatus.accepted: {UserRole.vendor, UserRole.admin},
    OrderStatus.rejected: {UserRole.vendor, UserRole.admin},
    OrderStatus.preparing: {UserRole.vendor, UserRole.admin},
    OrderStatus.ready_for_pickup: {UserRole.vendor, UserRole.admin},
    OrderStatus.rider_assigned: {UserRole.vendor, UserRole.admin},
    OrderStatus.picked_up: {UserRole.rider, UserRole.admin},
    OrderStatus.in_transit: {UserRole.rider, UserRole.admin},
    OrderStatus.delivered: {UserRole.rider, UserRole.admin},
    OrderStatus.delivery_failed: {UserRole.rider, UserRole.admin},
    OrderStatus.cancelled: {UserRole.customer, UserRole.vendor, UserRole.admin},
    OrderStatus.refunded: {UserRole.admin, "system"},
}


class IllegalTransitionError(Exception):
    pass


class UnauthorizedTransitionError(Exception):
    pass


def validate_transition(current: OrderStatus, target: OrderStatus, actor_role) -> None:
    allowed_next = ALLOWED_TRANSITIONS.get(current, set())
    if target not in allowed_next:
        raise IllegalTransitionError(f"Cannot move order from {current.value} to {target.value}")

    allowed_roles = TRANSITION_ROLES.get(target)
    if allowed_roles is not None and actor_role not in allowed_roles:
        role_name = getattr(actor_role, "value", actor_role)
        raise UnauthorizedTransitionError(
            f"Role '{role_name}' is not permitted to move an order to {target.value}"
        )
