"""Database tenant context used by PostgreSQL row-level-security policies."""

from contextlib import contextmanager

from django.db import connections
from django.db.backends.signals import connection_created
from django.dispatch import receiver


SETTING_NAMES = (
    "app.tenant_bypass",
    "app.tenant_superuser",
    "app.allowed_branches",
)


def _set(connection, **values):
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for name, value in values.items():
            cursor.execute("SELECT set_config(%s, %s, false)", [name, str(value)])


@receiver(connection_created)
def initialize_tenant_context(sender, connection, **kwargs):
    # Management commands, migrations, and workers start in an explicit system
    # context. Authenticated HTTP requests switch this off after identity lookup.
    _set(
        connection,
        **{
            "app.tenant_bypass": "on",
            "app.tenant_superuser": "off",
            "app.allowed_branches": "",
        },
    )


def activate_tenant_context(user, using="default"):
    connection = connections[using]
    is_superuser = getattr(user, "role", None) == "SUPER_ADMIN"
    branch_ids = ""
    if not is_superuser:
        branch_ids = ",".join(
            str(value)
            for value in user.get_accessible_branches().values_list("pk", flat=True)
        )
    _set(
        connection,
        **{
            "app.allowed_branches": branch_ids,
            "app.tenant_superuser": "on" if is_superuser else "off",
            "app.tenant_bypass": "off",
        },
    )


def allow_tenant_branches(branch_ids, using="default"):
    """Let the current request also reach these branches' rows.

    Row-level security is a backstop: callers must already have authorized the
    operation that needs the extra branches.
    """
    connection = connections[using]
    if connection.vendor != "postgresql" or not branch_ids:
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('app.allowed_branches', true)")
        current = {value for value in (cursor.fetchone()[0] or "").split(",") if value}
    allowed = current | {str(pk) for pk in branch_ids}
    _set(connection, **{"app.allowed_branches": ",".join(sorted(allowed))})


@contextmanager
def tenant_branches(branch_ids, using="default"):
    """Reach these branches' rows inside the block only.

    Use it in a transaction: if the block fails, PostgreSQL's rollback restores
    the previous setting.
    """
    connection = connections[using]
    if connection.vendor != "postgresql":
        yield
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('app.allowed_branches', true)")
        previous = cursor.fetchone()[0] or ""
    allow_tenant_branches(branch_ids, using=using)
    yield
    _set(connection, **{"app.allowed_branches": previous})


def row_level_security_enforced(using="default"):
    """False when row-level security cannot protect this connection.

    Either the role ignores the policies, or a transaction pooler (Neon's
    "-pooler" hosts) can swap the server connection that holds the tenant
    context, which would expose one user's branches to another.
    """
    connection = connections[using]
    if connection.vendor != "postgresql":
        return False
    if "-pooler." in str(connection.settings_dict.get("HOST", "")):
        return False
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT NOT (rolsuper OR rolbypassrls) FROM pg_roles "
            "WHERE rolname = current_user"
        )
        return cursor.fetchone()[0]


def reset_tenant_context(using="default"):
    connection = connections[using]
    if connection.connection is None:
        return
    _set(
        connection,
        **{
            "app.tenant_bypass": "on",
            "app.tenant_superuser": "off",
            "app.allowed_branches": "",
        },
    )
