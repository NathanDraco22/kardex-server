from __future__ import annotations

from kardex.core.policies.decisions import PolicyDecision


class BranchPolicy:
    """Reglas puras de autorización sobre sucursales.

    Solo el usuario ``root`` puede crear sucursales y cambiar su carácter
    comercial (``isCommerce``). El resto de los campos puede editarlos
    cualquier usuario autorizado por la capa HTTP.
    """

    ROOT_USER_ID = "root"

    def creation_decision(self, *, auth_user_id: str | None) -> PolicyDecision:
        """Valida si el usuario autenticado puede crear una sucursal."""
        if auth_user_id == self.ROOT_USER_ID:
            return PolicyDecision(allowed=True)
        return PolicyDecision(
            allowed=False,
            reason="Solo el usuario root puede crear sucursales.",
        )

    def commerce_change_decision(
        self,
        *,
        auth_user_id: str | None,
        current_is_commerce: bool,
        requested_is_commerce: bool | None,
    ) -> PolicyDecision:
        """Valida si el usuario puede cambiar el carácter comercial.

        Enviar ``isCommerce`` con el mismo valor actual no cuenta como cambio:
        el diálogo de edición envía siempre el campo y los usuarios autorizados
        deben poder seguir editando el resto de los datos.
        """
        if requested_is_commerce is None or requested_is_commerce == current_is_commerce:
            return PolicyDecision(allowed=True)
        if auth_user_id == self.ROOT_USER_ID:
            return PolicyDecision(allowed=True)
        return PolicyDecision(
            allowed=False,
            reason=(
                "Solo el usuario root puede cambiar una sucursal de comercial "
                "a no comercial (o viceversa)."
            ),
        )
