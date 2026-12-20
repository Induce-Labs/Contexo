"use client";

import Link from "next/link";
import { useState } from "react";
import { getApiBaseUrl } from "@/lib/api";

const clients = [
  {
    name: "ChatGPT",
    steps: [
      "Open Plugins and choose Add → Add custom MCP server. Enable developer mode if the option is hidden.",
      "Name it Contexo Knowledge, paste the server URL, and select OAuth. Use ChatGPT’s published identity if asked.",
      "Connect, sign in to Contexo, and approve read access.",
    ],
    help: "https://developers.openai.com/plugins/deploy/connect-chatgpt",
  },
  {
    name: "Claude",
    steps: [
      "Open Customize → Connectors, then choose Add → Custom → Web.",
      "Name it Contexo Knowledge, paste the server URL, and choose OAuth with Claude’s published identity (CIMD).",
      "Add the connector, sign in to Contexo, and approve read access.",
    ],
    help: "https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp",
  },
];

export default function McpPage() {
  const server = new URL("/knowledge/mcp", getApiBaseUrl()).href;
  const [status, setStatus] = useState("");

  async function copy(text: string, label: string) {
    try {
      await navigator.clipboard.writeText(text);
      setStatus(`${label} copied.`);
    } catch {
      setStatus("Clipboard unavailable. You can select and copy the text on this page.");
    }
  }

  return (
    <div className="max-w-5xl space-y-6">
      <header>
        <h1 className="font-display text-[40px] font-bold leading-none text-foreground">MCP</h1>
        <p className="mt-3 text-sm text-muted">Connect ChatGPT or Claude to read your saved Contexo Spaces.</p>
      </header>
      <section className="rounded-[24px] border border-border bg-surface p-5 sm:p-6" aria-label="MCP server">
        <h2 className="text-lg font-semibold">Server URL</h2>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <code className="min-w-0 flex-1 break-all rounded-xl border border-border px-3 py-2 text-sm">{server}</code>
          <button type="button" onClick={() => void copy(server, "Server URL")} className="rounded-full bg-ink px-4 py-2 text-sm font-semibold text-on-ink">Copy URL</button>
        </div>
        <p role="status" className="mt-2 min-h-5 text-sm text-muted">{status}</p>
      </section>
      <div className="grid gap-4 md:grid-cols-2">
        {clients.map(({ name, steps, help }) => (
          <section key={name} className="flex flex-col rounded-[24px] border border-border bg-surface p-5 sm:p-6">
            <h2 className="text-lg font-semibold">{name}</h2>
            <ol className="mb-5 mt-3 list-decimal space-y-2 pl-5 text-sm text-muted-strong">
              {steps.map(step => <li key={step}>{step}</li>)}
            </ol>
            <div className="mt-auto flex flex-wrap items-center gap-4 text-sm">
              <button type="button" onClick={() => void copy([`Connect Contexo to ${name}`, `Server URL: ${server}`, ...steps.map((step, index) => `${index + 1}. ${step}`)].join("\n"), `${name} instructions`)} className="rounded-full border border-border px-4 py-2 font-medium">Copy instructions</button>
              <a href={help} target="_blank" rel="noreferrer" className="underline">{name} setup help</a>
            </div>
          </section>
        ))}
      </div>
      <p className="text-sm text-muted">After connecting, ask “What have I saved in Contexo?” or <Link href="/auth/mcp-grants" className="underline">manage connected clients</Link>.</p>
    </div>
  );
}
