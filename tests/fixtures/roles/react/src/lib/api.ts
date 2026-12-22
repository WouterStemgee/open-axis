async function request(method: string, path: string, body?: unknown) {
  const response = await fetch(`/api${path}`, { method, body: JSON.stringify(body) });
  return response.json();
}

export const api = {
  get: (path: string) => request("GET", path),
  post: (path: string, body: unknown) => request("POST", path, body),
};
