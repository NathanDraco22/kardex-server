from __future__ import annotations

from typing import TYPE_CHECKING

from kardex.core.policies.app_settings import AppSettingsPolicy
from kardex.core.policies.decisions import PolicyDecision

if TYPE_CHECKING:
    from kardex.repos.v1.app_settings import AppSettingInDb


class CashMovementPolicy:
    """Reglas puras de los movimientos de caja libres.

    Los movimientos pueden vincularse a un turno o quedar anclados solo a la
    sucursal y al usuario creador. La política no consulta repositorios: el
    orquestador resuelve la configuración y el usuario autenticado.
    """

    def __init__(self, settings: AppSettingInDb | None = None) -> None:
        self._app_settings = AppSettingsPolicy(settings)

    @property
    def requires_open_shift(self) -> bool:
        """Indica si los movimientos exigen un turno abierto."""
        return self._app_settings.use_shifts

    def link_decision(self, shift_id: str | None) -> PolicyDecision:
        """Valida si el movimiento puede registrarse con el turno indicado."""
        if self.requires_open_shift and not shift_id:
            return PolicyDecision(
                allowed=False,
                reason=(
                    "Los turnos están habilitados: el movimiento de caja "
                    "requiere un turno abierto."
                ),
            )
        return PolicyDecision(allowed=True)

    def standalone_deletion_decision(
        self,
        *,
        auth_user_id: str | None,
        auth_user_role: str | None,
        created_by_id: str | None,
    ) -> PolicyDecision:
        """Valida la anulación de un movimiento sin turno."""
        if auth_user_id is None:
            return PolicyDecision(
                allowed=False,
                reason="No hay un usuario autenticado para anular el movimiento.",
            )
        if (
            auth_user_id == created_by_id
            or auth_user_id == "root"
            or auth_user_role == "Admin"
        ):
            return PolicyDecision(allowed=True)
        return PolicyDecision(
            allowed=False,
            reason=(
                "Solo el creador del movimiento, un rol Admin o el usuario "
                "root pueden anular movimientos de caja sin turno."
            ),
        )
