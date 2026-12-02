/** Plain-language messages for API error codes (contracts/errors.json). */
const MESSAGES = {
  network_error: "Can't reach the server. Check your connection and try again.",
  invalid_credentials: "That email/phone and password don't match.",
  account_exists: "An account with this email or phone already exists. Sign in instead.",
  organisation_required: "This account belongs to several businesses. Choose one to continue.",
  device_revoked: "This device has been blocked by your business. Ask an owner or manager.",
  entitlement_exceeded: "Your plan doesn't allow more of these. Upgrade to add more.",
  duplicate_code: "That code is already in use. Choose a different one.",
  permission_denied: "You don't have permission to do that.",
  throttled: "Too many attempts. Wait a minute and try again.",
  signup_closed: "This installation doesn't accept new businesses.",
};

/** First field-level message from a validation error, if any. */
function firstFieldError(errors) {
  if (!errors) return null;
  if (Array.isArray(errors)) return errors[0];
  for (const value of Object.values(errors)) {
    const message = firstFieldError(value);
    if (message) return message;
  }
  return typeof errors === "string" ? errors : null;
}

export function errorMessage(error) {
  if (!error) return "";
  if (error.code === "validation_error") {
    return firstFieldError(error.errors) || "Check the highlighted details and try again.";
  }
  return MESSAGES[error.code] || error.message || "Something went wrong. Please try again.";
}
