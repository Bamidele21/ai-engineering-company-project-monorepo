// Admin client for Part 3 department/arbiter assignments.

import { parseApiError } from "./api/errors";
import { AUTH_API_URL, authorizedFetch } from "./auth/client";
import type { ApprovalAccessUser } from "./auth/types";

export const APPROVAL_DEPARTMENTS = [
  "seleccion",
  "capacitacion",
  "soporte",
] as const;

export type ApprovalDepartment = (typeof APPROVAL_DEPARTMENTS)[number];

export const APPROVAL_DEPARTMENT_LABELS: Record<ApprovalDepartment, string> = {
  seleccion: "Talent selection",
  capacitacion: "Corporate training",
  soporte: "Customer support",
};

export function approvalAccessUrl(userId?: number): string {
  return userId
    ? `${AUTH_API_URL}/users/${userId}/approval-access`
    : `${AUTH_API_URL}/users/approval-access`;
}

export async function listApprovalAccess(): Promise<ApprovalAccessUser[]> {
  const response = await authorizedFetch(approvalAccessUrl());
  const payload = (await response.json().catch(() => null)) as unknown;
  if (!response.ok) {
    throw new Error(
      parseApiError(payload, "Approval assignments could not be loaded.")
    );
  }
  return Array.isArray(payload) ? (payload as ApprovalAccessUser[]) : [];
}

export async function updateApprovalAccess(
  userId: number,
  payload: { department_ids: string[]; is_arbiter: boolean }
): Promise<ApprovalAccessUser> {
  const response = await authorizedFetch(approvalAccessUrl(userId), {
    method: "PUT",
    body: JSON.stringify(payload),
  });
  const body = (await response.json().catch(() => null)) as unknown;
  if (!response.ok) {
    throw new Error(
      parseApiError(body, "The approval assignment could not be saved.")
    );
  }
  return body as ApprovalAccessUser;
}
