import { describe, expect, it, jest } from "@jest/globals";

jest.mock("../auth/client", () => ({
  AUTH_API_URL: "http://localhost:8000",
  authorizedFetch: jest.fn(),
}));

import { authorizedFetch } from "../auth/client";
import {
  approvalAccessUrl,
  listApprovalAccess,
  updateApprovalAccess,
} from "../approvers";

const authorizedFetchMock = authorizedFetch as jest.MockedFunction<
  typeof authorizedFetch
>;

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as unknown as Response;
}

describe("approval access client", () => {
  it("lists users with their assignments", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(200, [
        {
          id: 1,
          email: "javier@nexova.test",
          role: "user",
          is_active: true,
          department_ids: ["seleccion"],
          is_arbiter: false,
        },
      ])
    );

    const users = await listApprovalAccess();

    expect(users).toHaveLength(1);
    expect(users[0].department_ids).toEqual(["seleccion"]);
    const [url] = authorizedFetchMock.mock.calls[0];
    expect(url).toBe(approvalAccessUrl());
  });

  it("updates one user's departments and arbiter flag", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(200, {
        id: 4,
        email: "marcos@nexova.test",
        role: "admin",
        is_active: true,
        department_ids: ["seleccion", "capacitacion"],
        is_arbiter: true,
      })
    );

    const updated = await updateApprovalAccess(4, {
      department_ids: ["seleccion", "capacitacion"],
      is_arbiter: true,
    });

    expect(updated.is_arbiter).toBe(true);
    const [url, init] = authorizedFetchMock.mock.calls[0];
    expect(url).toBe(approvalAccessUrl(4));
    expect(init?.method).toBe("PUT");
    expect(JSON.parse(String(init?.body))).toEqual({
      department_ids: ["seleccion", "capacitacion"],
      is_arbiter: true,
    });
  });

  it("surfaces a permission error", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(403, { detail: "Only admins can manage approval access" })
    );
    await expect(listApprovalAccess()).rejects.toThrow(
      "Only admins can manage approval access"
    );
  });
});
