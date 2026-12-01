from __future__ import annotations

from kardex.core.policies.decisions import PolicyDecision


class PurchaseEntryBranchAccessPolicy:
    """Decide si el usuario autenticado puede operar compras en una sucursal.

    La semántica de ``branches`` es la misma del frontend: una lista vacía no
    significa "todas las sucursales", significa que el usuario no tiene
    ninguna asignada. Los roles ``Admin`` y el usuario ``root`` sí pueden
    operar cualquier sucursal, igual que el selector de sucursales de la app.

    La política no consulta repositorios: el controller resuelve el usuario,
    valida que la sucursal exista y le entrega los datos ya cargados.
    """

    def evaluate(
        self,
        *,
        branch_id: str,
        user_branches: list[str],
        role_name: str | None = None,
        username: str | None = None,
    ) -> PolicyDecision:
        if (username or "").strip().lower() == "root":
            return PolicyDecision(allowed=True)
        if role_name == "Admin":
            return PolicyDecision(allowed=True)

        normalized_branches = {
            branch.strip()
            for branch in user_branches
            if branch and branch.strip()
        }
        if branch_id in normalized_branches:
            return PolicyDecision(allowed=True)

        return PolicyDecision(
            allowed=False,
            reason=(
                "La sucursal no está asignada al usuario autenticado."
            ),
        )
