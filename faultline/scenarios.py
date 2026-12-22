"""Versioned built-in schedules and validated YAML input."""

from pathlib import Path

from .engine import replay

SCENARIOS = {
    "happy": ["order", "charge", "deliver"],
    "decline": ["order", "decline", "deliver"],
    "duplicate": ["order", "charge", "deliver", "duplicate"],
    "reorder": ["order", "decline", "charge", "reorder", "deliver"],
    "delay": ["order", "charge", "delay", "inspect", "inspect", "deliver"],
    "lost_delivery": ["order", "charge", "drop", "reconcile"],
    "timeout_before": ["order", "timeout_before", "charge", "deliver"],
    "timeout_after": ["order", "timeout_after", "charge", "deliver"],
    "interrupt": ["order", "charge", "interrupt", "reconcile"],
    "refund": ["order", "charge", "deliver", "refund", "deliver"],
    "duplicate_refund": ["order", "charge", "deliver", "refund", "deliver", "duplicate"],
    "composed": [
        "order",
        "timeout_after",
        "charge",
        "delay",
        "inspect",
        "inspect",
        "deliver",
        "duplicate",
    ],
}


def load_scenario(path: Path, target: str | None = None):
    from typing import Annotated, Literal

    import yaml
    from pydantic import BaseModel, ConfigDict, Field, StrictInt

    class Scenario(BaseModel):
        model_config = ConfigDict(extra="forbid")
        version: Literal[1]
        name: Annotated[str, Field(min_length=1, max_length=100)]
        target: Literal["vulnerable", "resilient"] = "vulnerable"
        amount: Annotated[StrictInt, Field(ge=1, le=99999999)] = 4999
        refund_amount: Annotated[StrictInt, Field(ge=1)] | None = None
        actions: Annotated[list[str], Field(min_length=1, max_length=30)]

    with path.open("rb") as handle:
        data = handle.read(16385)
    if len(data) > 16384:
        raise ValueError("Scenario is larger than 16 KiB")
    try:
        if any(isinstance(token, (yaml.AliasToken, yaml.AnchorToken)) for token in yaml.scan(data)):
            raise ValueError("YAML aliases and anchors are not supported")
        inputs = Scenario.model_validate(yaml.safe_load(data))
    except (ValueError, yaml.YAMLError, RecursionError) as error:
        raise ValueError("Invalid YAML scenario") from error
    return replay(inputs.actions, target or inputs.target, inputs.amount, inputs.refund_amount)
