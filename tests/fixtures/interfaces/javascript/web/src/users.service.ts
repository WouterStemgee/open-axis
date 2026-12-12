import { HttpClient } from "@angular/common/http";

export class UsersService {
  constructor(private http: HttpClient) {}

  create() {
    return this.http.post<unknown>("/api/users", {});
  }
}
