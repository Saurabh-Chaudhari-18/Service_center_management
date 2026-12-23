import importlib
from unittest import skipUnless

import pytest
from django.apps import apps
from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase

from core.models import Branch, Organization, Role, User
from customers.models import Customer
from tenancy.db_context import (
    activate_tenant_context,
    reset_tenant_context,
    row_level_security_enforced,
)


rls_migration = importlib.import_module(
    "tenancy.migrations.0001_tenant_row_level_security"
)


class TenantPolicyCoverageTests(SimpleTestCase):
    def test_every_direct_branch_model_has_an_rls_policy(self):
        excluded = {
            # Internal counters are only reached through a row-locked Branch
            # workflow and are not exposed as tenant resources.
            "core_branchsequence",
        }
        missing = []
        for model in apps.get_models():
            if model._meta.abstract:
                continue
            try:
                model._meta.get_field("branch")
            except Exception:
                continue
            table = model._meta.db_table
            if table not in rls_migration.TENANT_TABLES and table not in excluded:
                missing.append(table)
        assert missing == []

    def test_only_declared_resource_types_allow_universal_rows(self):
        universal = {
            table
            for table, allows_universal in rls_migration.TENANT_TABLES.items()
            if allows_universal
        }
        assert universal == {
            "billing_creditnote",
            "billing_invoice",
            "inventory_inventorycategory",
            "jobs_jobcard",
            "jobs_outsourcevendor",
        }


@skipUnless(connection.vendor == "postgresql", "PostgreSQL policy introspection")
class PostgreSQLTenantPolicyTests(TransactionTestCase):
    reset_sequences = False

    def test_all_tables_have_forced_row_level_security_and_policy(self):
        tables = tuple(rls_migration.TENANT_TABLES)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
                FROM pg_class c
                WHERE c.relname = ANY(%s)
                """,
                [list(tables)],
            )
            security = {
                name: (enabled, forced)
                for name, enabled, forced in cursor.fetchall()
            }
            cursor.execute(
                """
                SELECT tablename
                FROM pg_policies
                WHERE policyname = 'tenant_isolation'
                  AND tablename = ANY(%s)
                """,
                [list(tables)],
            )
            policies = {row[0] for row in cursor.fetchall()}

        assert set(security) == set(tables)
        assert all(enabled and forced for enabled, forced in security.values())
        assert policies == set(tables)


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row-level security")
class PostgreSQLTenantEnforcementTests(TestCase):
    """The policies must actually filter rows, not merely exist."""

    def test_database_role_cannot_bypass_policies(self):
        assert row_level_security_enforced(), (
            "Tests must use a role without SUPERUSER or BYPASSRLS; "
            "see deploy/postgres/app-role.sql."
        )

    def test_user_context_hides_other_branches(self):
        org = Organization.objects.create(name="Org", legal_name="Org")
        mine, other = (
            Branch.objects.create(organization=org, name=code, code=code, state_code="27")
            for code in ("AAA", "BBB")
        )
        for branch in (mine, other):
            Customer.objects.create(
                branch=branch, first_name=branch.code, mobile="9000000001"
            )
        user = User.objects.create_user(
            email="desk@test.com", password="testpass123", first_name="Desk",
            last_name="User", role=Role.RECEPTIONIST, organization=org,
        )
        user.branches.set([mine])

        activate_tenant_context(user)
        try:
            # Deliberately unfiltered: the database has to do the filtering.
            assert [c.branch_id for c in Customer.objects.all()] == [mine.pk]
        finally:
            reset_tenant_context()
        assert Customer.objects.count() == 2


def test_owner_can_create_branch_under_row_level_security(auth_client, org):
    from notifications.models import NotificationTemplate

    response = auth_client.post("/api/core/branches/", {
        "organization": str(org.pk), "name": "Pune", "code": "PUN",
        "email": "pune@test.com", "phone": "+919999999997",
        "address_line1": "1 Road", "city": "Pune", "state": "Maharashtra",
        "pincode": "411001", "state_code": "27",
    }, format="json")
    assert response.status_code == 201, response.data
    assert NotificationTemplate.objects.filter(branch_id=response.data["id"]).exists()


@pytest.mark.django_db
@pytest.mark.skipif(connection.vendor != "postgresql", reason="PostgreSQL only")
def test_pooled_host_is_reported_as_not_isolated(monkeypatch):
    monkeypatch.setitem(connection.settings_dict, "HOST", "ep-x-pooler.aws.neon.tech")
    assert row_level_security_enforced() is False
