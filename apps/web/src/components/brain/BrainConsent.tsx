"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { fetchBrainConsent, updateBrainConsent, type BrainConsent as Consent } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

const button = "rounded-xl border border-border px-4 py-2 text-sm hover:bg-accent-soft disabled:opacity-50";
const card = "mt-4 rounded-2xl border border-border bg-surface p-5 text-sm";
const REASONS: Record<string, string> = {
  kill_switch: "Processing is paused for everyone",
  user_limit: "Today's processing limit for your account was reached",
  global_limit: "Today's processing limit for the service was reached",
  not_eligible: "Your account is not in the pilot",
  provider_failed: "The AI provider did not answer",
  invalid_output: "The AI response could not be used",
  billing_unconfirmed: "Stopped so the same content is not paid for twice",
  already_paid: "Stopped so the same content is not paid for twice",
  request_too_large: "The content is too large to process",
  retry_limit: "Failed three times",
  no_text: "There is no readable text",
  needs_reprocessing: "The content needs to be extracted again",
};

export function BrainConsent() {
  const [state, setState] = useState<Consent | null>(null);
  const [agreed, setAgreed] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    void getAccessJwt().then(fetchBrainConsent).then(result => { if (active) setState(result); })
      .catch(e => { if (active) setError(e instanceof Error ? e.message : "Something went wrong."); });
    return () => { active = false; };
  }, []);

  async function choose(granted: boolean) {
    if (!state) return;
    setBusy(true); setError("");
    try { setState(await updateBrainConsent(await getAccessJwt(), granted, state.policy_version)); setAgreed(false); }
    catch (e) { setError(e instanceof Error ? e.message : "Something went wrong."); }
    finally { setBusy(false); }
  }

  const status = !state ? "" : state.needs_renewal ? "The terms changed. AI processing is off until you agree again."
    : state.granted ? "You have turned AI processing on." : "AI processing is off.";
  const waitingForService = state?.granted && !(state.processing_enabled && state.eligible);

  return <section className="w-full max-w-2xl">
    <p className="text-sm"><Link href="/brain" className="underline">← Brain</Link></p>
    <h1 className="mt-2 text-3xl font-semibold">AI processing for Brain</h1>
    <p className="mt-2 text-sm text-muted">Brain already shows your Collections and saved items. This setting is only about using AI to find topics in them.</p>
    {error && <p role="alert" className="mt-4 text-sm text-danger">{error}</p>}
    {!state ? !error && <p className="mt-4 text-sm text-muted">Loading…</p> : <>
      <div className={card}>
        <h2 className="font-semibold">Your choice</h2>
        <p className="mt-2" aria-live="polite">{status}</p>
        {state.consented_at && <p className="mt-1 text-muted">Since {new Date(state.consented_at).toLocaleString()}.</p>}
        {waitingForService && <p className="mt-1 text-muted">Nothing is being processed yet: {state.eligible ? "processing is paused." : "your account is not in the pilot."}</p>}
        {state.granted ? <button className={`${button} mt-3`} disabled={busy} onClick={() => void choose(false)}>Turn off and cancel waiting items</button> : <>
          <label className="mt-3 flex items-start gap-2"><input type="checkbox" className="mt-1" checked={agreed} onChange={e => setAgreed(e.target.checked)} />
            <span>I have read what is sent and to whom, and I want AI to find topics in content I save from now on.</span></label>
          <button className={`${button} mt-3`} disabled={busy || !agreed} onClick={() => void choose(true)}>Turn on AI processing</button>
        </>}
      </div>
      <div className={card}>
        <h2 className="font-semibold">What is processed</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          <li>Only items you have put in a Collection. Items outside a Collection are never processed.</li>
          <li>The text extracted from the item, up to about 24,000 characters. Long documents are sampled. Text read from images and files counts as extracted text.</li>
          <li>Only content extracted after you turn this on. Nothing is processed retroactively. An older item is included only if it is extracted again.</li>
        </ul>
        <h2 className="mt-4 font-semibold">Who processes it</h2>
        <p className="mt-2">The text is sent to {state.provider}, which passes it to a company that runs the AI model{state.model ? ` (${state.model})` : ""}.</p>
        <h2 className="mt-4 font-semibold">Retention, and its limits</h2>
        <p className="mt-2">Contexo asks {state.provider} to use only model hosts that do not collect data{state.zero_retention_required ? " and that offer zero data retention" : ""}. This depends on those companies keeping their stated policies; Contexo cannot verify or enforce what they do. Their own logging for abuse prevention or legal reasons may still apply.</p>
        <h2 className="mt-4 font-semibold">Turning it off</h2>
        <p className="mt-2">Waiting items are cancelled and no new ones are sent. A request already sent cannot be recalled, and its result is discarded. Topics created earlier stay in your Brain; ask us if you want them removed.</p>
        <p className="mt-2"><Link href="/privacy" className="underline">Privacy policy</Link></p>
      </div>
      <div className={card}>
        <h2 className="font-semibold">Processing status</h2>
        <dl className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-5">{(["waiting", "processing", "done", "skipped", "stopped"] as const).map(key =>
          <div key={key}><dt className="capitalize text-muted">{key}</dt><dd className="text-lg font-semibold">{state.items[key]}</dd></div>)}</dl>
        {Object.entries(state.reasons).length > 0 && <ul className="mt-3 list-disc space-y-1 pl-5 text-muted">{Object.entries(state.reasons).map(([code, n]) =>
          <li key={code}>{REASONS[code] ?? "Could not be processed"}: {n}</li>)}</ul>}
      </div>
    </>}
  </section>;
}
