"""Deterministic FastAPI sandbox API with intentional, reproducible defects.

Self-contained local target for end-to-end testing and mentor demonstrations.
Never depends on flaky external public APIs.
"""

from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel

app = FastAPI(title="QE Sandbox API", version="1.0.0")

# In-memory seed state
USERS: dict[int, dict[str, Any]] = {
    1: {"id": 1, "name": "Alice", "email": "alice@example.com", "role": "user"},
    2: {"id": 2, "name": "Bob", "email": "bob@example.com", "role": "user"},
    3: {"id": 3, "name": "Carol", "email": "carol@example.com", "role": "admin"},
}
ORDERS: dict[int, dict[str, Any]] = {
    101: {"id": 101, "user_id": 1, "total": 42.00, "status": "paid"},
    102: {"id": 102, "user_id": 2, "total": 99.50, "status": "pending"},
}
NEXT_USER_ID = 4
NEXT_ORDER_ID = 103


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------
class UserCreate(BaseModel):
    name: str
    email: str
    role: str = "user"


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    role: str


class OrderOut(BaseModel):
    id: int
    user_id: int
    total: float
    status: str


class ErrorOut(BaseModel):
    error: str
    code: int


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@app.get("/users", response_model=list[UserOut])
def list_users() -> list[dict[str, Any]]:
    """List all users."""
    return list(USERS.values())


@app.get("/users/{user_id}", response_model=UserOut)
def get_user(user_id: int) -> dict[str, Any]:
    """Get a single user by id.

    Intentional defect: boundary overflow on very large ids raises an
    unhandled exception -> 500 instead of a clean 404.
    """
    if user_id > 1_000_000:
        _ = 1 / 0  # intentional ZeroDivisionError -> 500 on boundary overflow
    if user_id not in USERS:
        raise HTTPException(status_code=404, detail="user not found")
    return USERS[user_id]


@app.post("/users", response_model=UserOut, status_code=201)
def create_user(payload: UserCreate) -> dict[str, Any]:
    """Create a new user.

    Intentional defect: boundary overflow on unreasonably long names raises
    an unhandled exception -> 500 instead of a clean 400/422.
    """
    global NEXT_USER_ID
    if len(payload.name) > 10_000:
        raise RuntimeError("name too long")  # intentional 500 on boundary overflow
    user = {
        "id": NEXT_USER_ID,
        "name": payload.name,
        "email": payload.email,
        "role": payload.role,
    }
    USERS[NEXT_USER_ID] = user
    NEXT_USER_ID += 1
    return user


@app.get("/admin/secrets", response_model=dict[str, Any])
def admin_secrets(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """Sensitive admin route.

    Intentional defect: missing auth guard — returns secrets even without a
    valid Authorization header.
    """
    return {"secret": "super-secret-value", "token": "abc123"}


@app.get("/orders/{order_id}")
def get_order(order_id: int) -> dict[str, Any]:
    """Get an order by id.

    Intentional defect: response schema mismatch — declares OrderOut but
    returns an extra undocumented field `internal_flag` for order 101.
    """
    if order_id not in ORDERS:
        raise HTTPException(status_code=404, detail="order not found")
    order = dict(ORDERS[order_id])
    if order_id == 101:
        order["internal_flag"] = True  # schema drift / extra field
    return order


@app.get("/health")
def health() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "ok"}


@app.get("/orders", response_model=list[OrderOut])
def list_orders(
    status: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List orders, optionally filtered by status."""
    results = list(ORDERS.values())
    if status:
        results = [o for o in results if o["status"] == status]
    return results
