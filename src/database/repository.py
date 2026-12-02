"""Parameterized PostgreSQL repository for VendorGuard AI."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from src.models.schemas import (
    CheckResult,
    DecisionResult,
    NotificationStatus,
    RunStatus,
    UploadedDocument,
    VendorSubmissionInput,
    WorkflowStage,
)
from src.settings import BlocklistSeedEntry
from src.utils.logger import fingerprint_account_number, mask_account_number


class VendorRepository:
    """Data access layer using parameterized SQL only."""

    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def create_submission(
        self,
        submission_id: UUID,
        data: VendorSubmissionInput,
        normalized_legal_name: str,
        normalized_bank_holder_name: str,
        parent_submission_id: UUID | None = None,
    ) -> UUID:
        raw_account = data.bank_account_number.get_secret_value()
        account_fp = fingerprint_account_number(raw_account)
        account_last4 = (mask_account_number(raw_account) or "")[-4:]

        sql = """
            INSERT INTO submissions (
                id, parent_submission_id, country,
                legal_name, normalized_legal_name,
                contact_name, contact_email, contact_phone,
                gstin, pan,
                bank_holder_name, normalized_bank_holder_name,
                account_fingerprint, account_last4, ifsc
            ) VALUES (
                %s, %s, %s,
                %s, %s,
                %s, %s, %s,
                %s, %s,
                %s, %s,
                %s, %s, %s
            )
            ON CONFLICT (id) DO NOTHING;
        """
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        submission_id,
                        parent_submission_id,
                        data.country,
                        data.legal_name,
                        normalized_legal_name,
                        data.contact_name,
                        str(data.contact_email),
                        data.contact_phone,
                        data.gstin.upper().strip(),
                        data.pan.upper().strip(),
                        data.bank_account_holder_name,
                        normalized_bank_holder_name,
                        account_fp,
                        account_last4,
                        data.ifsc.upper().strip(),
                    ),
                )
            conn.commit()
        return submission_id

    def create_documents(self, submission_id: UUID, documents: list[UploadedDocument]) -> None:
        if not documents:
            return
        sql = """
            INSERT INTO documents (
                id, submission_id, expected_type, original_filename,
                mime_type, byte_size, sha256, storage_path, page_count
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING;
        """
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                for doc in documents:
                    cur.execute(
                        sql,
                        (
                            doc.document_id,
                            submission_id,
                            doc.expected_type.value,
                            doc.original_filename,
                            doc.mime_type,
                            doc.byte_size,
                            doc.sha256,
                            doc.storage_path,
                            doc.page_count,
                        ),
                    )
            conn.commit()

    def create_run(
        self,
        run_id: UUID,
        submission_id: UUID,
        graph_version: str,
        policy_version: str,
        llm_model: str,
    ) -> UUID:
        sql = """
            INSERT INTO workflow_runs (
                id, submission_id, status, current_stage,
                graph_version, policy_version, llm_model
            ) VALUES (%s, %s, %s, %s, %s, %s, %s);
        """
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        run_id,
                        submission_id,
                        RunStatus.RUNNING.value,
                        WorkflowStage.INITIALIZE_RUN.value,
                        graph_version,
                        policy_version,
                        llm_model,
                    ),
                )
            conn.commit()
        return run_id

    def update_run_status(
        self,
        run_id: UUID,
        status: RunStatus,
        current_stage: WorkflowStage,
        decision: str | None = None,
        decision_summary: str | None = None,
        error_code: str | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        sql = """
            UPDATE workflow_runs
            SET status = %s,
                current_stage = %s,
                decision = COALESCE(%s, decision),
                decision_summary = COALESCE(%s, decision_summary),
                error_code = COALESCE(%s, error_code),
                completed_at = COALESCE(%s, completed_at)
            WHERE id = %s;
        """
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        status.value,
                        current_stage.value,
                        decision,
                        decision_summary,
                        error_code,
                        completed_at,
                        run_id,
                    ),
                )
            conn.commit()

    def append_run_event(
        self,
        run_id: UUID,
        event_type: str,
        stage: WorkflowStage,
        status: str,
        safe_payload: dict[str, Any] | None = None,
    ) -> int:
        sql = """
            INSERT INTO run_events (run_id, sequence_no, event_type, stage, status, safe_payload)
            VALUES (
                %s,
                COALESCE((SELECT MAX(sequence_no) FROM run_events WHERE run_id = %s), 0) + 1,
                %s, %s, %s, %s
            )
            RETURNING sequence_no;
        """
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        run_id,
                        run_id,
                        event_type,
                        stage.value,
                        status,
                        Jsonb(safe_payload or {}),
                    ),
                )
                row = cur.fetchone()
            conn.commit()
        return int(row["sequence_no"]) if row else 1

    def save_check_results(self, run_id: UUID, results: list[CheckResult]) -> None:
        if not results:
            return
        sql = """
            INSERT INTO check_results (
                id, run_id, check_code, status, severity, message,
                submitted_value_masked, extracted_value_masked,
                similarity_score, document_id, page_number, evidence_excerpt
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
        """
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                for item in results:
                    cur.execute(
                        sql,
                        (
                            uuid4(),
                            run_id,
                            item.check_code,
                            item.status.value,
                            item.severity.value,
                            item.message,
                            item.submitted_value_masked,
                            item.extracted_value_masked,
                            item.similarity_score,
                            item.document_id,
                            item.evidence.page_number if item.evidence else None,
                            item.evidence.excerpt if item.evidence else None,
                        ),
                    )
            conn.commit()

    def save_decision(self, run_id: UUID, decision: DecisionResult) -> UUID:
        decision_id = uuid4()
        sql = """
            INSERT INTO decisions (
                id, run_id, decision, policy_version,
                reason_codes, corrective_actions, summary
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (run_id) DO NOTHING;
        """
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        decision_id,
                        run_id,
                        decision.decision.value,
                        decision.policy_version,
                        Jsonb(decision.reason_codes),
                        Jsonb(decision.corrective_actions),
                        decision.summary,
                    ),
                )
            conn.commit()
        return decision_id

    def upsert_approved_vendor(
        self,
        source_submission_id: UUID,
        legal_name: str,
        normalized_legal_name: str,
        gstin: str,
        pan: str,
        account_fingerprint: str,
        account_last4: str,
        ifsc: str,
    ) -> UUID:
        vendor_id = uuid4()
        sql = """
            INSERT INTO vendors (
                id, source_submission_id, legal_name, normalized_legal_name,
                gstin, pan, account_fingerprint, account_last4, ifsc, status
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'APPROVED')
            ON CONFLICT (gstin) DO UPDATE
            SET updated_at = NOW()
            RETURNING id;
        """
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        vendor_id,
                        source_submission_id,
                        legal_name,
                        normalized_legal_name,
                        gstin.upper().strip(),
                        pan.upper().strip(),
                        account_fingerprint,
                        account_last4,
                        ifsc.upper().strip(),
                    ),
                )
                row = cur.fetchone()
            conn.commit()
        return UUID(str(row["id"])) if row else vendor_id

    def save_notification(
        self,
        run_id: UUID,
        channel: str,
        recipient_masked: str,
        subject: str,
        body: str,
        status: NotificationStatus,
        failure_code: str | None = None,
    ) -> UUID:
        notification_id = uuid4()
        now = datetime.now(UTC)
        delivered_at = now if status == NotificationStatus.DELIVERED else None
        sql = """
            INSERT INTO notifications (
                id, run_id, channel, recipient_masked, subject, body,
                status, failure_code, attempted_at, delivered_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (run_id, channel) DO NOTHING
            RETURNING id;
        """
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        notification_id,
                        run_id,
                        channel,
                        recipient_masked,
                        subject,
                        body,
                        status.value,
                        failure_code,
                        now,
                        delivered_at,
                    ),
                )
                row = cur.fetchone()
            conn.commit()
        return UUID(str(row["id"])) if row else notification_id

    def seed_blocklist(self, entries: list[BlocklistSeedEntry]) -> None:
        if not entries:
            return
        sql = """
            INSERT INTO blocklist_entries (
                id, match_type, match_value_normalized, reason_code, reason, active
            ) VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (match_type, match_value_normalized) WHERE active = TRUE
            DO NOTHING;
        """
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                for entry in entries:
                    cur.execute(
                        sql,
                        (
                            uuid4(),
                            entry.match_type,
                            entry.match_value.strip().upper(),
                            entry.reason_code,
                            entry.reason,
                            entry.active,
                        ),
                    )
            conn.commit()

    def get_run(self, run_id: UUID) -> dict[str, Any] | None:
        sql = "SELECT * FROM workflow_runs WHERE id = %s;"
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (run_id,))
            return cur.fetchone()

    def get_run_events(self, run_id: UUID) -> list[dict[str, Any]]:
        sql = "SELECT * FROM run_events WHERE run_id = %s ORDER BY sequence_no ASC;"
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (run_id,))
            return list(cur.fetchall())

    def get_check_results(self, run_id: UUID) -> list[dict[str, Any]]:
        sql = "SELECT * FROM check_results WHERE run_id = %s ORDER BY created_at ASC;"
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (run_id,))
            return list(cur.fetchall())

    def get_decision(self, run_id: UUID) -> dict[str, Any] | None:
        sql = "SELECT * FROM decisions WHERE run_id = %s;"
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (run_id,))
            return cur.fetchone()

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        sql = """
            SELECT wr.*, s.legal_name, s.gstin, s.pan
            FROM workflow_runs wr
            JOIN submissions s ON s.id = wr.submission_id
            ORDER BY wr.started_at DESC
            LIMIT %s;
        """
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (limit,))
            return list(cur.fetchall())

    def get_inbox_notifications(self, limit: int = 50) -> list[dict[str, Any]]:
        sql = """
            SELECT n.*, wr.decision, s.legal_name
            FROM notifications n
            JOIN workflow_runs wr ON wr.id = n.run_id
            JOIN submissions s ON s.id = wr.submission_id
            WHERE n.channel = 'IN_APP'
            ORDER BY n.created_at DESC
            LIMIT %s;
        """
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (limit,))
            return list(cur.fetchall())

    def find_active_blocklist_matches(
        self,
        pan: str,
        gstin: str,
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT * FROM blocklist_entries
            WHERE active = TRUE
              AND (
                  (match_type = 'PAN' AND match_value_normalized = %s)
                  OR (match_type = 'GSTIN' AND match_value_normalized = %s)
              );
        """
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (pan.upper().strip(), gstin.upper().strip()))
            return list(cur.fetchall())

    def find_vendor_by_gstin(self, gstin: str) -> dict[str, Any] | None:
        sql = "SELECT * FROM vendors WHERE gstin = %s;"
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (gstin.upper().strip(),))
            return cur.fetchone()

    def find_vendor_by_pan(self, pan: str) -> list[dict[str, Any]]:
        sql = "SELECT * FROM vendors WHERE pan = %s;"
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (pan.upper().strip(),))
            return list(cur.fetchall())

    def find_vendor_by_account_fingerprint(self, account_fingerprint: str) -> list[dict[str, Any]]:
        sql = "SELECT * FROM vendors WHERE account_fingerprint = %s;"
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (account_fingerprint,))
            return list(cur.fetchall())

    def clear_demo_history(self) -> None:
        """Clear all run, submission, notification, and vendor records while keeping blocklist_entries."""
        sql = (
            "TRUNCATE TABLE notifications, decisions, check_results, extracted_fields, "
            "run_events, workflow_runs, documents, vendors, submissions CASCADE;"
        )
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(sql)
            conn.commit()

    def delete_run_submission(self, run_id: UUID) -> bool:
        """Delete a single run's submission (cascades to run, checks, decision, notifications) and any linked vendor."""
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT submission_id FROM workflow_runs WHERE id = %s;", (run_id,))
            row = cur.fetchone()
            if not row:
                return False
            submission_id = row["submission_id"]
            cur.execute("DELETE FROM vendors WHERE source_submission_id = %s;", (submission_id,))
            cur.execute("DELETE FROM submissions WHERE id = %s;", (submission_id,))
            conn.commit()
            return True
