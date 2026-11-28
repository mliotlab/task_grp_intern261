import { api } from "./client";

export interface User {
  id: string;
  email: string;
}

export interface Credentials {
  email: string;
  password: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export const authApi = {
  register: (body: Credentials) =>
    api<User>("/v1/auth/register", { method: "POST", body: JSON.stringify(body) }),
  login: (body: Credentials) =>
    api<TokenResponse>("/v1/auth/login", { method: "POST", body: JSON.stringify(body) }),
  me: () => api<User>("/v1/auth/me"),
};
