"""Strict data boundaries; these types do not authenticate their caller."""
from __future__ import annotations

from copy import deepcopy
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

SAFE_INTEGER = 2**53 - 1
IdText = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128,
                                         pattern=r"^[A-Za-z][A-Za-z0-9_.:-]*$")]
Sha256 = Annotated[str, StringConstraints(strict=True, min_length=64, max_length=64,
                                         pattern=r"^[a-f0-9]{64}$")]
ShortText = Annotated[str, StringConstraints(strict=True, max_length=4096)]
VersionText = Annotated[str, StringConstraints(strict=True, min_length=5, max_length=64,
    pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[A-Za-z0-9.-]+)?$")]
NonNegativeInt = Annotated[int, Field(strict=True, ge=0, le=SAFE_INTEGER)]
PositiveInt = Annotated[int, Field(strict=True, ge=1, le=SAFE_INTEGER)]
FiniteCoordinate = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=-1e9, le=1e9)]


class ContractError(ValueError):
    """Safe code only: no raw user token, path, document or traceback in a DTO."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class FrozenModel(BaseModel):
    model_config = ConfigDict(
        strict=True, frozen=True, extra="forbid", validate_default=True,
        revalidate_instances="always", hide_input_in_errors=True,
        allow_inf_nan=False,
    )

    @classmethod
    def model_construct(cls, *args: Any, **kwargs: Any) -> Self:
        raise TypeError("Unvalidated construction is not a boundary API")

    def validated_copy(self, **updates: Any) -> Self:
        data = {name: getattr(self, name) for name in type(self).model_fields}
        return type(self).model_validate(data | updates)

    def model_copy(self, *, update: dict[str, Any] | None = None, deep: bool = False) -> Self:
        data = {name: getattr(self, name) for name in type(self).model_fields}
        if deep:
            data = deepcopy(data)
        return type(self).model_validate(data | (update or {}))


class SafeError(FrozenModel):
    code: IdText
    message_key: IdText
    retryable: bool
    correlation_id: IdText
    affected_ids: tuple[IdText, ...] = Field(default=(), max_length=256)
