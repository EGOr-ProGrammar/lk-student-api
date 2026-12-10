import { say } from "./dom.js";

const base = "/api/v1";
const storageKey = "lk-admin-session";

export const state = { session: null, current: "users" };

export function storeSession(value) {
  state.session = value;
  sessionStorage.setItem(storageKey, JSON.stringify(value));
}

export function clearSession() {
  state.session = null;
  sessionStorage.removeItem(storageKey);
  document.querySelector("#login-view").hidden = false;
  document.querySelector("#app-view").hidden = true;
  document.querySelector("#logout").hidden = true;
}

export function savedSession() {
  return sessionStorage.getItem(storageKey);
}

export async function call(path, options) {
  const opts = options || {};
  const headers = {};
  if (state.session) headers.Authorization = "Bearer " + state.session.accessToken;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  const query = opts.query ? "?" + new URLSearchParams(opts.query).toString() : "";
  const send = () => fetch(base + path + query, {
    method: opts.method || "GET",
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  let response = await send();
  if (response.status === 401 && state.session && path !== "/auth/login" && path !== "/auth/refresh") {
    const refreshed = await fetch(base + "/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refreshToken: state.session.refreshToken }),
    });
    if (!refreshed.ok) {
      clearSession();
      throw new Error("Сессия закончилась. Войдите снова.");
    }
    storeSession(await refreshed.json());
    headers.Authorization = "Bearer " + state.session.accessToken;
    response = await send();
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const fields = data.fieldErrors
      ? Object.entries(data.fieldErrors).map(([key, value]) => key + ": " + value).join("; ")
      : "";
    const error = new Error((data.message || "Запрос не выполнен") + (fields ? " (" + fields + ")" : ""));
    error.status = response.status;
    throw error;
  }
  return data;
}

export function showLogin() {
  clearSession();
  say("Вход для роли администратора. Время занятий вводится по Москве.");
}
