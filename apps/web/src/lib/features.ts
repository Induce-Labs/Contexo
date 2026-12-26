/**
 * Whether people are offered AI processing for Brain. Off unless the site is built with the flag, so the pilot
 * shows no way to opt in. This only hides the screens: consent, budgets and kill switches are enforced by the API.
 */
export const brainAiOffered = process.env.NEXT_PUBLIC_BRAIN_AI === "true";
