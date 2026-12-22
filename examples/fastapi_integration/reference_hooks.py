"""Copy over the generated stub for the reference app's full integration."""

from dataclasses import asdict

from faultline.sdk import PaymentState, ReadClient, TestClient, TestOrder


def create_order(client: TestClient, order: TestOrder) -> None:
    client.post("/test-orders", asdict(order))


def start_payment(client: TestClient, order: TestOrder) -> None:
    client.post(f"/test-orders/{order.id}/start-payment", {})


def read_payment(client: ReadClient, order: TestOrder) -> PaymentState:
    row = client.get(f"/test-orders/{order.id}")
    return PaymentState(
        str(row["payment_id"]),
        int(str(row["amount"])),
        str(row["currency"]),
        "succeeded" if row["status"] == "paid" else "pending",
    )


def read_order(client: ReadClient, order: TestOrder) -> str:
    return str(client.get(f"/test-orders/{order.id}")["status"])


def read_fulfillments(client: ReadClient, order: TestOrder) -> int:
    return int(str(client.get(f"/test-orders/{order.id}")["fulfillment"]))


def read_refunds(client: ReadClient, order: TestOrder) -> int:
    return int(str(client.get(f"/test-orders/{order.id}")["refunds"]))
