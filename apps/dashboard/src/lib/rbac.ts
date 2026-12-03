import type { UserRole } from "./api";

export type NavKey =
  | "overview"
  | "parties"
  | "invoices"
  | "payments"
  | "imports"
  | "approvals"
  | "exceptions"
  | "notifications"
  | "reports"
  | "users"
  | "audit"
  | "settings";

export interface NavItemConfig {
  key: NavKey;
  href: string;
  roles: readonly UserRole[];
}

export const ROLE_LABELS: Record<UserRole, string> = {
  owner_admin: "Owner / Admin",
  accounts_manager: "Accounts Manager",
  accounts_staff: "Accounts Staff",
  supervisor_approver: "Supervisor / Approver",
  readonly_viewer: "Read-only Viewer",
};

export const NAV_ITEMS: readonly NavItemConfig[] = [
  {
    key: "overview",
    href: "/",
    roles: ["owner_admin", "accounts_manager", "accounts_staff", "supervisor_approver", "readonly_viewer"],
  },
  {
    key: "parties",
    href: "/parties",
    roles: ["owner_admin", "accounts_manager", "accounts_staff", "supervisor_approver", "readonly_viewer"],
  },
  {
    key: "invoices",
    href: "/invoices",
    roles: ["owner_admin", "accounts_manager", "accounts_staff", "supervisor_approver", "readonly_viewer"],
  },
  {
    key: "payments",
    href: "/payments",
    roles: ["owner_admin", "accounts_manager", "accounts_staff", "readonly_viewer"],
  },
  {
    key: "imports",
    href: "/imports",
    roles: ["owner_admin", "accounts_manager", "accounts_staff"],
  },
  {
    key: "approvals",
    href: "/approvals",
    roles: ["owner_admin", "supervisor_approver"],
  },
  {
    key: "exceptions",
    href: "/exceptions",
    roles: ["owner_admin", "accounts_manager", "accounts_staff", "supervisor_approver"],
  },
  {
    key: "notifications",
    href: "/notifications",
    roles: ["owner_admin", "accounts_manager", "accounts_staff", "supervisor_approver", "readonly_viewer"],
  },
  {
    key: "reports",
    href: "/reports",
    roles: ["owner_admin", "accounts_manager", "accounts_staff", "supervisor_approver", "readonly_viewer"],
  },
  {
    key: "users",
    href: "/users",
    roles: ["owner_admin"],
  },
  {
    key: "audit",
    href: "/audit",
    roles: ["owner_admin"],
  },
  {
    key: "settings",
    href: "/settings",
    roles: ["owner_admin", "accounts_manager"],
  },
];

export function getNavItemsForRole(role: UserRole): readonly NavItemConfig[] {
  return NAV_ITEMS.filter((item) => item.roles.includes(role));
}
