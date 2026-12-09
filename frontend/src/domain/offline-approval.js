/**
 * The text a till signs when a manager approves without internet (step 4.5, ADR-038,
 * spike S6). The server builds the same text from the record it receives and checks the
 * signature (apps.approvals.services.offline_message); both run the shared vectors in
 * contracts/test-vectors/offline-approval.json.
 *
 * Amount and percent are written exactly as the till has them. The server compares them with
 * its own figures only after checking the signature, so no number formatting has to agree.
 */

export const MESSAGE_PREFIX = "acpos-approval-v1";

/**
 * @param {{ delegation_id: string, action: string, record_id: string, target_type: string,
 *   target_id: string, amount: string|null, currency: string, percent?: string|null,
 *   requested_by: string, signed_at: string }} fields
 * @returns {string}
 */
export function offlineMessage(fields) {
  return [
    MESSAGE_PREFIX,
    `delegation:${fields.delegation_id}`,
    `action:${fields.action}`,
    `record:${fields.record_id}`,
    `target:${fields.target_type}:${fields.target_id}`,
    `amount:${fields.amount ?? ""} ${fields.currency}`,
    `percent:${fields.percent ?? ""}`,
    `requested_by:${fields.requested_by}`,
    `signed_at:${fields.signed_at}`,
  ].join("\n");
}
