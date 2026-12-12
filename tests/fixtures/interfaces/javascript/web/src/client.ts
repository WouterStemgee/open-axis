import axios from "axios";

const api = axios.create({ baseURL: "/" });

export async function order(id: string) {
  return fetch(`/orders/${id}`);
}

export async function createOrder() {
  return fetch("/orders", { method: "POST" });
}

export function user(id: string) {
  return api.get(`/api/users/${id}`);
}

export function external() {
  return axios.get("https://example.com/orders/1");
}
