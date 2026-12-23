"use client";

import React, {
  createContext,
  useContext,
  useEffect,
  useState,
  useCallback,
} from "react";
import { usePathname } from "next/navigation";
import { featureForRoute, type FeatureKey } from "@/lib/features";
import { tokenManager } from "@/lib/api/client";
import { ApiError } from "@/lib/api/client";
import { authApi } from "@/lib/api/services";
import type {
  AuthUser,
  Branch,
  UserRole,
  UserPermissions,
  OrganizationBranding,
} from "@/types";
import { ROLE_PERMISSIONS as fallbackPermissions } from "@/types";
import { organizationsApi } from "@/lib/api/services";

// =====================================================
// Auth Context Types
// =====================================================

interface AuthState {
  user: AuthUser | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  currentBranch: Branch | null;
  accessibleBranches: Branch[];
  organizationBranding: OrganizationBranding | null;
}

interface AuthContextValue extends AuthState {
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  switchBranch: (branchId: string) => Promise<void>;
  refreshUser: () => Promise<void>;
  hasPermission: (permission: keyof UserPermissions) => boolean;
  isRole: (...roles: UserRole[]) => boolean;
  /** Whether the Super Admin has this feature switched on (default: current branch). */
  hasFeature: (feature: FeatureKey, branchId?: string) => boolean;
  /** True if the current branch has GST enabled (default: true if no branch set) */
  gstEnabled: boolean;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

function isMissingRefreshSession(error: unknown): boolean {
  if (!(error instanceof ApiError) || error.status !== 400) {
    return false;
  }

  if (typeof error.message === "string" && error.message.includes("refresh")) {
    return true;
  }

  const data = error.responseData;
  if (typeof data === "object" && data !== null) {
    const refresh = (data as Record<string, unknown>).refresh;
    return (
      typeof refresh === "string" ||
      (Array.isArray(refresh) && refresh.length > 0)
    );
  }

  return false;
}

// =====================================================
// Auth Provider Component
// =====================================================

export function AuthProvider({
  children,
  initialUser = null,
}: {
  children: React.ReactNode;
  initialUser?: AuthUser | null;
}) {
  const [state, setState] = useState<AuthState>({
    user: initialUser,
    isLoading: !initialUser,
    isAuthenticated: Boolean(initialUser),
    currentBranch: initialUser?.current_branch ?? null,
    accessibleBranches: initialUser?.accessible_branches ?? [],
    organizationBranding: null,
  });

  // Restore the signed HTTP-only cookie session without exposing tokens to JS.
  useEffect(() => {
    let isMounted = true;

    const initializeAuth = async () => {
      try {
        // The server already checked the session when it supplied the user.
        if (!initialUser) {
          const session = await authApi.refreshToken();
          if (!session.authenticated) {
            tokenManager.clearTokens();
            if (isMounted) {
              setState({
                user: null,
                isLoading: false,
                isAuthenticated: false,
                currentBranch: null,
                accessibleBranches: [],
                organizationBranding: null,
              });
            }
            return;
          }
        }

        // Fetch current user
        const user = initialUser ?? (await authApi.getMe());
        const branches = await authApi.getMyBranches();

        // Determine current branch
        const storedBranchId = tokenManager.getCurrentBranchId();
        let currentBranch =
          branches.find((b) => b.id === storedBranchId) || null;

        // If no stored branch or invalid, use first accessible branch
        if (!currentBranch && branches.length > 0) {
          currentBranch = branches[0];
          tokenManager.setCurrentBranchId(branches[0].id);
        }

        // Fetch branding data for current user's organization
        let branding: OrganizationBranding | null = null;
        try {
          branding = await organizationsApi.getBranding();
        } catch {
          // Fallback branding if endpoint fails
          branding = {
            name: "ServiceHub",
            tagline: "Management System",
            logo: null,
            primary_color: "#6366f1",
            favicon: null,
          };
        }

        if (isMounted) {
          setState({
            user,
            isLoading: false,
            isAuthenticated: true,
            currentBranch,
            accessibleBranches: branches,
            organizationBranding: branding,
          });
        }
      } catch (error) {
        if (initialUser) {
          console.error("Failed to load branches:", error);
          return;
        }
        if (!isMissingRefreshSession(error)) {
          console.error("Auth initialization failed:", error);
        }
        tokenManager.clearTokens();
        if (isMounted) {
          setState({
            user: null,
            isLoading: false,
            isAuthenticated: false,
            currentBranch: null,
            accessibleBranches: [],
            organizationBranding: null,
          });
        }
      }
    };

    initializeAuth();

    return () => {
      isMounted = false;
    };
  }, [initialUser]);

  // Login function
  const login = useCallback(async (email: string, password: string) => {
    setState((prev) => ({ ...prev, isLoading: true }));

    try {
      await authApi.login(email, password);

      const user = await authApi.getMe();
      const branches = await authApi.getMyBranches();

      // Set first branch as current
      let currentBranch: Branch | null = null;
      if (branches.length > 0) {
        currentBranch = branches[0];
        tokenManager.setCurrentBranchId(branches[0].id);
      }

      // Fetch branding data
      let branding: OrganizationBranding | null = null;
      try {
        branding = await organizationsApi.getBranding();
      } catch {
        branding = {
          name: "ServiceHub",
          tagline: "Management System",
          logo: null,
          primary_color: "#6366f1",
          favicon: null,
        };
      }

      setState({
        user,
        isLoading: false,
        isAuthenticated: true,
        currentBranch,
        accessibleBranches: branches,
        organizationBranding: branding,
      });
    } catch (error) {
      setState((prev) => ({ ...prev, isLoading: false }));
      throw error;
    }
  }, []);

  // Logout function
  const logout = useCallback(() => {
    authApi.logout().catch(() => {
      /* still clear local session if API is unreachable */
    });
    tokenManager.clearTokens();
    setState({
      user: null,
      isLoading: false,
      isAuthenticated: false,
      currentBranch: null,
      accessibleBranches: [],
      organizationBranding: null,
    });
  }, []);

  // Switch branch
  const switchBranch = useCallback(
    async (branchId: string) => {
      const branch = state.accessibleBranches.find((b) => b.id === branchId);

      if (!branch) {
        throw new Error("Branch not accessible");
      }

      try {
        await authApi.setCurrentBranch(branchId);
        tokenManager.setCurrentBranchId(branchId);
        setState((prev) => ({ ...prev, currentBranch: branch }));
      } catch (error) {
        console.error("Failed to switch branch:", error);
        throw error;
      }
    },
    [state.accessibleBranches],
  );

  // Refresh user data
  const refreshUser = useCallback(async () => {
    if (!state.isAuthenticated) return;

    try {
      const user = await authApi.getMe();
      const branches = await authApi.getMyBranches();

      let branding: OrganizationBranding | null = null;
      try {
        branding = await organizationsApi.getBranding();
      } catch {
        branding = state.organizationBranding;
      }

      setState((prev) => ({
        ...prev,
        user,
        accessibleBranches: branches,
        organizationBranding: branding,
      }));
    } catch (error) {
      console.error("Failed to refresh user:", error);
    }
  }, [state.isAuthenticated, state.organizationBranding]);

  const hasFeature = useCallback(
    (feature: FeatureKey, branchId = state.currentBranch?.id): boolean => {
      if (state.user?.role === "SUPER_ADMIN") return true;
      const disabled = state.user?.disabled_features ?? {};
      // Until a branch is chosen, a feature counts as on if any branch has it.
      const lists = branchId && disabled[branchId] ? [disabled[branchId]] : Object.values(disabled);
      if (lists.length === 0) return feature !== "today_screen";
      return lists.some((list) => !list.includes(feature));
    },
    [state.user, state.currentBranch],
  );

  // Check if user has a specific permission
  const hasPermission = useCallback(
    (permission: keyof UserPermissions): boolean => {
      if (!state.user) return false;
      if (permission.endsWith("Inventory") && !hasFeature("inventory")) return false;
      if (permission === "canViewPickups" && !hasFeature("pickups")) return false;
      // Prefer DB-driven permissions from API response
      if (state.user.permissions) {
        return state.user.permissions[permission] ?? false;
      }
      // Fallback to static map if API didn't return permissions
      const rolePerms = fallbackPermissions[state.user.role];
      return rolePerms ? rolePerms[permission] : false;
    },
    [state.user, hasFeature],
  );

  // Check if user has one of the specified roles
  const isRole = useCallback(
    (...roles: UserRole[]): boolean => {
      if (!state.user) return false;
      return roles.includes(state.user.role);
    },
    [state.user],
  );

  const value: AuthContextValue = {
    ...state,
    login,
    logout,
    switchBranch,
    refreshUser,
    hasPermission,
    isRole,
    hasFeature,
    gstEnabled: state.currentBranch?.gst_enabled ?? true,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// =====================================================
// Custom Hook
// =====================================================

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);

  if (context === undefined) {
    throw new Error("useAuth must be used within an AuthProvider");
  }

  return context;
}

// =====================================================
// HOC for Protected Routes
// =====================================================

interface ProtectedRouteProps {
  children: React.ReactNode;
  requiredRoles?: UserRole[];
  requiredPermission?: keyof UserPermissions;
  fallback?: React.ReactNode;
}

export function ProtectedRoute({
  children,
  requiredRoles,
  requiredPermission,
  fallback,
}: ProtectedRouteProps) {
  const { isAuthenticated, isLoading, user, hasPermission, isRole, hasFeature } = useAuth();
  const feature = featureForRoute(usePathname());
  const [shouldRedirect, setShouldRedirect] = React.useState(false);

  React.useEffect(() => {
    if (!isLoading && (!isAuthenticated || !user)) {
      setShouldRedirect(true);
    }
  }, [isLoading, isAuthenticated, user]);

  React.useEffect(() => {
    if (
      shouldRedirect &&
      typeof window !== "undefined" &&
      !window.location.pathname.startsWith("/login")
    ) {
      window.location.href = `/login?next=${encodeURIComponent(
        window.location.pathname + window.location.search
      )}`;
    }
  }, [shouldRedirect]);

  // Show loading state
  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <div className="text-center">
          <div className="spinner mx-auto" />
          <p className="mt-3 text-sm text-neutral-500 dark:text-neutral-400 font-medium">Loading…</p>
        </div>
      </div>
    );
  }

  // Redirect to login if not authenticated
  if (!isAuthenticated || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <div className="text-center">
          <div className="spinner mx-auto" />
          <p className="mt-3 text-sm text-neutral-500 dark:text-neutral-400 font-medium">Redirecting to login…</p>
        </div>
      </div>
    );
  }

  if (feature && !hasFeature(feature)) {
    return (
      <div className="flex min-h-screen items-center justify-center px-4">
        <div className="text-center">
          <h1 className="text-2xl font-bold text-neutral-900 dark:text-neutral-100">
            Not in your plan
          </h1>
          <p className="mt-2 text-neutral-600 dark:text-neutral-400">
            This feature is switched off for you or this branch. Please contact your provider to use it.
          </p>
          <a
            href="/dashboard"
            className="inline-flex mt-5 items-center justify-center rounded-lg px-4 py-2.5 text-sm font-semibold bg-primary-600 hover:bg-primary-700 text-white"
          >
            Go to Dashboard
          </a>
        </div>
      </div>
    );
  }

  // Check role access
  if (requiredRoles && !isRole(...requiredRoles)) {
    return (
      fallback || (
        <div className="flex min-h-screen items-center justify-center">
          <div className="text-center">
            <h1 className="text-2xl font-bold text-neutral-900 dark:text-neutral-100">
              Access Denied
            </h1>
            <p className="mt-2 text-neutral-600 dark:text-neutral-400">
              You do not have permission to access this page.
            </p>
            <a
              href="/dashboard"
              className="inline-flex mt-5 items-center justify-center rounded-lg px-4 py-2.5 text-sm font-semibold bg-primary-600 hover:bg-primary-700 text-white"
            >
              Go to Dashboard
            </a>
          </div>
        </div>
      )
    );
  }

  // Check permission access
  if (requiredPermission && !hasPermission(requiredPermission)) {
    return (
      fallback || (
        <div className="flex min-h-screen items-center justify-center">
          <div className="text-center">
            <h1 className="text-2xl font-bold text-neutral-900 dark:text-neutral-100">
              Access Denied
            </h1>
            <p className="mt-2 text-neutral-600 dark:text-neutral-400">
              You do not have permission to access this page.
            </p>
            <a
              href="/dashboard"
              className="inline-flex mt-5 items-center justify-center rounded-lg px-4 py-2.5 text-sm font-semibold bg-primary-600 hover:bg-primary-700 text-white"
            >
              Go to Dashboard
            </a>
          </div>
        </div>
      )
    );
  }

  return <>{children}</>;
}
