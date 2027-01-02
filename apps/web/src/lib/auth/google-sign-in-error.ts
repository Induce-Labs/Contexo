/** Google sign-in failures on the app sign-in page, named for the product the person came from. */
export function googleSignInError(code: string | null | undefined, product: "Contexo" | "coLift") {
  switch (code) {
    case "access_denied":
      return "Google sign-in was cancelled.";
    case "state_mismatch":
    case "state_not_found":
    case "invalid_signature":
      return `This authorization request is no longer valid. Start a fresh connection from ${product === "coLift" ? "coLift" : "your MCP client"}.`;
    case "account_not_linked":
    case "account_already_linked":
      return `Use the Google account already linked to your ${product} account.`;
    default:
      return `Google sign-in failed. If your ${product} account is shown above, you can continue with it.`;
  }
}
