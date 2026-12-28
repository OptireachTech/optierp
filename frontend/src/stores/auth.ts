// Auth store: session lifecycle around the JWT access token (in memory)
// and the httpOnly refresh cookie (managed by the browser).

import { defineStore } from "pinia";
import { api, setAccessToken, setActiveCompany } from "@/api/client";
import type { TokenResponse, User } from "@/types/core";

/** ``POST /auth/otp/request``. ``simulated_code`` is set only in development simulation, where no
 *  message is sent and the code is shown on screen instead. */
export interface OtpRequestOut {
  mobile: string;
  channel: string;
  expires_in: number;
  resend_after: number;
  simulated: boolean;
  simulated_code: string | null;
  message: string;
}

interface AuthState {
  userId: string | null;
  email: string | null;
  fullName: string | null;
  companyId: string | null;
  roles: string[];
  profile: User | null;
  initialized: boolean;
  mustChangePassword: boolean;
}

export const useAuthStore = defineStore("auth", {
  state: (): AuthState => ({
    userId: null,
    email: null,
    fullName: null,
    companyId: null,
    roles: [],
    profile: null,
    initialized: false,
    mustChangePassword: false,
  }),
  getters: {
    isAuthenticated: (state) => state.userId !== null,
    isSystemManager: (state) => state.roles.includes("System Manager"),
  },
  actions: {
    applyToken(token: TokenResponse) {
      setAccessToken(token.access_token);
      setActiveCompany(token.company_id);
      this.userId = token.user_id;
      this.email = token.email;
      this.fullName = token.full_name;
      this.companyId = token.company_id;
      this.roles = token.roles;
      this.mustChangePassword = !!token.must_change_password;
    },
    async login(email: string, password: string): Promise<void> {
      const resp = await api.post<TokenResponse>("/auth/login", { email, password });
      this.applyToken(resp.data);
    },
    async requestSignInCode(mobile: string): Promise<OtpRequestOut> {
      return (await api.post<OtpRequestOut>("/auth/otp/request", { mobile })).data;
    },
    async loginWithCode(mobile: string, code: string): Promise<void> {
      const resp = await api.post<TokenResponse>("/auth/otp/verify", { mobile, code });
      this.applyToken(resp.data);
    },
    async restoreSession(): Promise<void> {
      // Called once at startup: the refresh cookie silently restores the session.
      try {
        const resp = await api.post<TokenResponse>("/auth/refresh");
        this.applyToken(resp.data);
      } catch {
        // not logged in — stay anonymous
      } finally {
        this.initialized = true;
      }
    },
    async fetchProfile(): Promise<void> {
      const resp = await api.get<User>("/auth/me");
      this.profile = resp.data;
    },
    async changePassword(currentPassword: string, newPassword: string): Promise<void> {
      const resp = await api.post<TokenResponse>("/auth/change-password", {
        current_password: currentPassword,
        new_password: newPassword,
      });
      this.applyToken(resp.data);
    },
    async switchCompany(companyId: string): Promise<void> {
      const resp = await api.post<TokenResponse>("/auth/switch-company", { company_id: companyId });
      this.applyToken(resp.data);
    },
    async logout(): Promise<void> {
      try {
        await api.post("/auth/logout");
      } finally {
        setAccessToken(null);
        setActiveCompany(null);
        this.$reset();
        this.initialized = true;
      }
    },
  },
});
