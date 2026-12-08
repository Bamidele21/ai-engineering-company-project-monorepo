"use client";
/* eslint-disable react-hooks/set-state-in-effect */

import { useCallback, useEffect, useState } from "react";

import { BackofficeShell } from "@/components/backoffice/BackofficeShell";
import {
  APPROVAL_DEPARTMENTS,
  APPROVAL_DEPARTMENT_LABELS,
  listApprovalAccess,
  updateApprovalAccess,
  type ApprovalDepartment,
} from "@/lib/approvers";
import type { ApprovalAccessUser } from "@/lib/auth/types";

export default function ApproversPage() {
  const [users, setUsers] = useState<ApprovalAccessUser[]>([]);
  const [draft, setDraft] = useState<
    Record<number, { department_ids: string[]; is_arbiter: boolean }>
  >({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [savingId, setSavingId] = useState<number | null>(null);
  const [savedId, setSavedId] = useState<number | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const records = await listApprovalAccess();
      setUsers(records);
      setDraft(
        Object.fromEntries(
          records.map((user) => [
            user.id,
            {
              department_ids: [...user.department_ids],
              is_arbiter: user.is_arbiter,
            },
          ])
        )
      );
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Approval assignments could not be loaded."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const toggleDepartment = (userId: number, department: ApprovalDepartment) => {
    setSavedId(null);
    setDraft((current) => {
      const entry = current[userId] ?? {
        department_ids: [],
        is_arbiter: false,
      };
      const has = entry.department_ids.includes(department);
      return {
        ...current,
        [userId]: {
          ...entry,
          department_ids: has
            ? entry.department_ids.filter((value) => value !== department)
            : [...entry.department_ids, department],
        },
      };
    });
  };

  const toggleArbiter = (userId: number) => {
    setSavedId(null);
    setDraft((current) => {
      const entry = current[userId] ?? {
        department_ids: [],
        is_arbiter: false,
      };
      return {
        ...current,
        [userId]: { ...entry, is_arbiter: !entry.is_arbiter },
      };
    });
  };

  const save = async (userId: number) => {
    const entry = draft[userId];
    if (!entry) {
      return;
    }
    setSavingId(userId);
    setError("");
    setSavedId(null);
    try {
      const updated = await updateApprovalAccess(userId, entry);
      setUsers((current) =>
        current.map((user) => (user.id === userId ? updated : user))
      );
      setSavedId(userId);
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "The assignment could not be saved."
      );
    } finally {
      setSavingId(null);
    }
  };

  return (
    <BackofficeShell
      eyebrow="Nexova / Administration"
      title="Approval access"
      initials="AA"
      connectedLabel="Supplier Directory API connected locally"
      pageClassName="rfp-page"
    >
      <section className="rfp-hero" id="overview">
        <div>
          <p>Part 3 governance</p>
          <h2>Who signs off each proposal section.</h2>
          <span>
            Assign Javier, Elena, and Roberto to their departments, and Marcos
            as the fixed arbiter. Every approval action is recorded against the
            signed-in user.
          </span>
        </div>
        <b>
          SIGN
          <br />
          OFF
        </b>
      </section>

      <section className="rfp-panel" aria-labelledby="approvers-title">
        <header className="rfp-panel-header">
          <div>
            <p>Users / Approval roles</p>
            <h2 id="approvers-title">Department approvers</h2>
            <span>
              Changes take effect on the user&apos;s next authenticated request.
            </span>
          </div>
          <button type="button" className="rfp-refresh" onClick={load}>
            Refresh
          </button>
        </header>

        {error ? (
          <div className="rfp-list-state" role="alert">
            <span>{error}</span>
            <button type="button" onClick={load}>
              Try again
            </button>
          </div>
        ) : null}

        {!error && loading ? (
          <p className="rfp-list-state" role="status">
            Loading users…
          </p>
        ) : null}

        {!error && !loading ? (
          <div className="rfp-table-wrap">
            <table className="rfp-table">
              <thead>
                <tr>
                  <th scope="col">User</th>
                  <th scope="col">Departments</th>
                  <th scope="col">Arbiter</th>
                  <th scope="col">
                    <span className="rfp-visually-hidden">Save</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {users.map((user) => {
                  const entry = draft[user.id] ?? {
                    department_ids: [],
                    is_arbiter: false,
                  };
                  return (
                    <tr key={user.id}>
                      <td>
                        <strong>{user.email}</strong>
                        <small>
                          {user.role} · {user.is_active ? "active" : "inactive"}
                        </small>
                      </td>
                      <td>
                        <div className="rfp-approval-checks">
                          {APPROVAL_DEPARTMENTS.map((department) => (
                            <label key={`${user.id}-${department}`}>
                              <input
                                type="checkbox"
                                checked={entry.department_ids.includes(
                                  department
                                )}
                                onChange={() =>
                                  toggleDepartment(user.id, department)
                                }
                              />
                              <span>
                                {APPROVAL_DEPARTMENT_LABELS[department]}
                              </span>
                            </label>
                          ))}
                        </div>
                      </td>
                      <td>
                        <label className="rfp-approval-checks">
                          <input
                            type="checkbox"
                            checked={entry.is_arbiter}
                            onChange={() => toggleArbiter(user.id)}
                          />
                          <span>Fixed arbiter</span>
                        </label>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="rfp-generate"
                          disabled={savingId === user.id}
                          onClick={() => save(user.id)}
                        >
                          {savingId === user.id
                            ? "Saving…"
                            : savedId === user.id
                              ? "Saved"
                              : "Save"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>
    </BackofficeShell>
  );
}
