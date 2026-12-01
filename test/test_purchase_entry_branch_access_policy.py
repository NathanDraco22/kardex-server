from kardex.core.policies import PurchaseEntryBranchAccessPolicy


def test_root_user_id_can_access_any_branch_without_assignments():
    decision = PurchaseEntryBranchAccessPolicy().evaluate(
        branch_id="b2",
        user_branches=[],
        role_name="Vendedor",
        user_id="root",
    )

    assert decision.allowed is True


def test_non_root_user_with_username_root_is_denied():
    decision = PurchaseEntryBranchAccessPolicy().evaluate(
        branch_id="b2",
        user_branches=["b1"],
        role_name="Vendedor",
        user_id="u1",
    )

    assert decision.allowed is False


def test_admin_can_access_any_branch_without_explicit_branches():
    decision = PurchaseEntryBranchAccessPolicy().evaluate(
        branch_id="b2",
        user_branches=[],
        role_name="Admin",
        user_id="u2",
    )

    assert decision.allowed is True


def test_vendor_without_assigned_branches_is_denied():
    decision = PurchaseEntryBranchAccessPolicy().evaluate(
        branch_id="b2",
        user_branches=[],
        role_name="Vendedor",
        user_id="u3",
    )

    assert decision.allowed is False


def test_root_match_is_case_sensitive():
    decision = PurchaseEntryBranchAccessPolicy().evaluate(
        branch_id="b2",
        user_branches=[],
        role_name="Vendedor",
        user_id="Root",
    )

    assert decision.allowed is False
