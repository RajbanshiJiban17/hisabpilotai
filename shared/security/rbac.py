"""Role-Based Access Control (RBAC) permissions matrix for the 5 proposal roles (§2.2)."""

from __future__ import annotations

from enum import StrEnum

from shared.db.models.enums import UserRole


class Permission(StrEnum):
    DASHBOARD_READ = "dashboard:read"
    REPORTS_READ = "reports:read"
    REPORTS_EXPORT = "reports:export"

    PARTIES_READ = "parties:read"
    PARTIES_WRITE_NOTES = "parties:write_notes"
    CONTACTS_WRITE = "contacts:write"

    INVOICES_READ = "invoices:read"
    INVOICES_DISPUTE = "invoices:dispute"

    PAYMENTS_READ = "payments:read"
    PAYMENTS_RECONCILE = "payments:reconcile"

    IMPORTS_READ = "imports:read"
    IMPORTS_MANAGE = "imports:manage"
    MAPPINGS_MANAGE = "mappings:manage"

    EXCEPTIONS_READ = "exceptions:read"
    EXCEPTIONS_RESOLVE = "exceptions:resolve"

    APPROVALS_READ = "approvals:read"
    APPROVALS_DECIDE = "approvals:decide"

    POLICIES_READ = "policies:read"
    POLICIES_MANAGE = "policies:manage"

    TEMPLATES_MANAGE = "templates:manage"
    NOTIFICATIONS_READ = "notifications:read"
    NOTIFICATIONS_TRIGGER = "notifications:trigger"

    USERS_READ = "users:read"
    USERS_MANAGE = "users:manage"

    SETTINGS_READ = "settings:read"
    SETTINGS_MANAGE = "settings:manage"
    GO_LIVE_APPROVE = "settings:go_live_approve"

    AUDIT_READ = "audit:read"
    AUDIT_VERIFY = "audit:verify"


ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.OWNER_ADMIN: frozenset(Permission),
    UserRole.ACCOUNTS_MANAGER: frozenset(
        {
            Permission.DASHBOARD_READ,
            Permission.REPORTS_READ,
            Permission.REPORTS_EXPORT,
            Permission.PARTIES_READ,
            Permission.PARTIES_WRITE_NOTES,
            Permission.CONTACTS_WRITE,
            Permission.INVOICES_READ,
            Permission.INVOICES_DISPUTE,
            Permission.PAYMENTS_READ,
            Permission.PAYMENTS_RECONCILE,
            Permission.IMPORTS_READ,
            Permission.IMPORTS_MANAGE,
            Permission.MAPPINGS_MANAGE,
            Permission.EXCEPTIONS_READ,
            Permission.EXCEPTIONS_RESOLVE,
            Permission.POLICIES_READ,
            Permission.NOTIFICATIONS_READ,
            Permission.SETTINGS_READ,
        }
    ),
    UserRole.ACCOUNTS_STAFF: frozenset(
        {
            Permission.DASHBOARD_READ,
            Permission.REPORTS_READ,
            Permission.PARTIES_READ,
            Permission.PARTIES_WRITE_NOTES,
            Permission.INVOICES_READ,
            Permission.PAYMENTS_READ,
            Permission.IMPORTS_READ,
            Permission.EXCEPTIONS_READ,
            Permission.NOTIFICATIONS_READ,
            Permission.SETTINGS_READ,
        }
    ),
    UserRole.SUPERVISOR_APPROVER: frozenset(
        {
            Permission.DASHBOARD_READ,
            Permission.REPORTS_READ,
            Permission.PARTIES_READ,
            Permission.INVOICES_READ,
            Permission.EXCEPTIONS_READ,
            Permission.EXCEPTIONS_RESOLVE,
            Permission.APPROVALS_READ,
            Permission.APPROVALS_DECIDE,
            Permission.POLICIES_READ,
            Permission.NOTIFICATIONS_READ,
            Permission.SETTINGS_READ,
        }
    ),
    UserRole.READONLY_VIEWER: frozenset(
        {
            Permission.DASHBOARD_READ,
            Permission.REPORTS_READ,
            Permission.PARTIES_READ,
            Permission.INVOICES_READ,
            Permission.PAYMENTS_READ,
            Permission.NOTIFICATIONS_READ,
            Permission.SETTINGS_READ,
        }
    ),
}


def role_has_permission(role: UserRole, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, frozenset())
